"""Governed, read-only HTTP transport for GitLab API access.

Every GitLab request in a reporting run must pass through one instance of this
class so that the rolling request-rate ceiling, origin checks and explicit
request/retry handling apply to profile lookups, pagination, comparison reads
and optional diffs alike. Only GET requests are supported.
"""

import collections
import contextlib
import datetime
import email.utils
import functools
import math
import re
import sys
import time
import urllib.parse

import requests
import requests.adapters

from .redaction import choose_marker, is_redactable_secret, redact_text

RATE_LIMIT_REQUESTS = 3
RATE_LIMIT_WINDOW_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = 20
MAX_PAGE_POSITION = 2_147_483_647

KIND_HTTP = "http"
KIND_INVALID_JSON = "invalid_json"
KIND_WRONG_SHAPE = "wrong_shape"
KIND_CONTINUATION = "continuation"
KIND_TERMINAL = "terminal"

_SANITIZED_FALLBACK_MESSAGES = (
    "details withheld",
    "reason omitted",
    "diagnostic suppressed",
    "message withheld",
    "n/a",
    "withheld",
)

_TERMINAL_STOP_WORDINGS = {
    "repeated throttle": (
        (
            "repeated throttle (throttled again after one retry)",
            "repeated throttle",
        ),
        ("throttled again after one retry", "throttled again after one retry"),
        (
            "second consecutive rate limit response",
            "second consecutive rate limit response",
        ),
    ),
    "unusable retry delay": (
        ("unusable retry delay", "unusable retry delay"),
        ("invalid retry-after header", "invalid retry-after header"),
        ("unreadable throttling wait hint", "unreadable throttling wait hint"),
    ),
    "retry delay exceeds cap": (
        (
            "retry delay exceeds cap (cannot honor retry delay)",
            "retry delay exceeds cap",
        ),
        (
            "server wait exceeds the allowed maximum",
            "server wait exceeds the allowed maximum",
        ),
        (
            "throttle wait longer than the permitted limit",
            "throttle wait longer than the permitted limit",
        ),
    ),
}

_KIND_FALLBACK_WORDINGS = {
    KIND_HTTP: (
        "Connection failed; check the service and try again.",
        "Remote request failed; inspect connectivity and retry.",
    ),
    KIND_INVALID_JSON: (
        "Invalid response data; check the service response.",
        "Response decoding failed; inspect the server output.",
    ),
    KIND_WRONG_SHAPE: (
        "Unexpected response structure; check the service response.",
        "Response format mismatch; inspect server output.",
    ),
    KIND_CONTINUATION: (
        "Unsafe continuation or target; check the server links.",
        "Paging or destination rejected; inspect the service URL.",
    ),
    KIND_TERMINAL: (
        "Throttling stopped requests; check the service limits.",
        "Rate limit stopped reads; inspect server delay settings.",
    ),
}

_GENERIC_FALLBACK_WORDINGS = (
    "Unexpected transport failure; details withheld.",
    "Guarded transport call failed; retry the operation.",
)


def _trailing_token_prefix(text, token):
    if not is_redactable_secret(token):
        return ""
    max_length = min(len(token) - 1, len(text))
    for length in range(max_length, 0, -1):
        if token.startswith(text[-length:]):
            return text[-length:]
    return ""


class _GuardedEmissionContext:
    """Tail context shared by every guarded direct-transport stderr payload."""

    def __init__(self):
        self._streams = {}
        self._order_tail = ""

    def tail_contexts(self, stream):
        tails = []
        channel = self._streams.get(stream, "")
        if channel:
            tails.append(channel)
        if self._order_tail and self._order_tail != channel:
            tails.append(self._order_tail)
        return tails

    def record(self, stream, payload, token):
        previous = self._streams.get(stream, "")
        self._streams[stream] = _trailing_token_prefix(previous + payload, token)
        self._order_tail = _trailing_token_prefix(self._order_tail + payload, token)


_GUARDED_EMISSIONS = _GuardedEmissionContext()


def redaction_marker(secret):
    """Return a marker that does not contain or overlap the credential.

    Returns ``None`` when no eligible marker exists so callers withhold unsafe
    output instead of using an unchecked fallback.
    """
    return choose_marker([secret])


def redact_secret_value(text, secret):
    """Replace a credential with a verified marker that cannot overlap it.

    Nonblank strings are eligible exactly as supplied without trimming or
    stringifying ineligible inputs. An exhausted replacement withholds the
    affected text (returns ``""``).
    """
    value = str(text)
    if not is_redactable_secret(secret):
        return value
    redacted = redact_text(value, [secret])
    return "" if redacted is None else redacted


class GitLabTransportError(RuntimeError):
    """Raised when a governed GitLab read cannot complete safely."""

    def __init__(self, message, kind=KIND_HTTP):
        super().__init__(message)
        self.kind = kind


class GitLabReadFailure(GitLabTransportError):
    """Typed nonterminal read failure with a safe user-facing diagnostic."""


def _protect_diagnostics(method):
    """Protect the complete error at the public transport boundary."""

    @functools.wraps(method)
    def protected(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except GitLabTransportError as error:
            message = self._safe_diagnostic(str(error), error.kind)
            error_type, kind = type(error), error.kind
        raise error_type(message, kind=kind) from None

    return protected


class RollingRateGate:
    """Allow at most ``limit`` request starts in any rolling ``window``."""

    def __init__(
        self,
        clock,
        sleeper,
        limit=RATE_LIMIT_REQUESTS,
        window=RATE_LIMIT_WINDOW_SECONDS,
    ):
        self._clock = clock
        self._sleeper = sleeper
        self._limit = limit
        self._window = window
        self._starts = collections.deque()

    def acquire(self):
        while True:
            now = self._clock()
            while self._starts and now - self._starts[0] >= self._window:
                self._starts.popleft()
            if len(self._starts) < self._limit:
                self._starts.append(now)
                return
            wait = self._window - (now - self._starts[0])
            if wait <= 0:
                continue
            self._sleeper(wait)


class GitLabTransport:
    """Sequential, gated, read-only transport for one GitLab instance."""

    def __init__(
        self,
        instance_url,
        token,
        http_client=None,
        clock=time.monotonic,
        sleeper=time.sleep,
        wall_clock=time.time,
        timeout=DEFAULT_TIMEOUT_SECONDS,
        max_retry_delay=60.0,
        gate=None,
    ):
        self.instance_url = instance_url.rstrip("/")
        parsed = urllib.parse.urlsplit(self.instance_url)
        self.origin = (parsed.scheme.lower(), parsed.netloc.lower())
        self._token = token
        self._clock = clock
        self._sleeper = sleeper
        self._wall_clock = wall_clock
        self._timeout = timeout
        self._max_retry_delay = max_retry_delay
        self._terminal_error = None
        self._terminal_reason = None
        self._gate = gate or RollingRateGate(
            clock, sleeper, RATE_LIMIT_REQUESTS, RATE_LIMIT_WINDOW_SECONDS
        )
        self._http_client = http_client or self._new_session()

    @property
    def terminal_error(self):
        """Return the latched terminal-stop message, or None while healthy."""
        return self._terminal_error

    @property
    def terminal_reason(self):
        """Return the safe cause of the latched terminal stop, if any."""
        return self._terminal_reason

    def _stop_terminal(self, context, wordings):
        """Latch a verified terminal stop, preferring token-free wording."""
        if self._terminal_error is None:
            message, reason = self._choose_terminal_wording(context, wordings)
            self._terminal_error = message
            self._terminal_reason = reason
        raise GitLabTransportError(self._terminal_error, kind=KIND_TERMINAL)

    def _choose_terminal_wording(self, context, wordings):
        """Return the first wording pair whose reason survives sanitization."""
        fallback = None
        for detail, reason in wordings:
            message = self._safe_diagnostic(
                f"Could not fetch {context}: {detail}", KIND_TERMINAL
            )
            safe_reason = self._safe_diagnostic(reason, KIND_TERMINAL)
            if fallback is None:
                fallback = (message, safe_reason)
            if detail in message and reason in safe_reason:
                return message, safe_reason
        return fallback

    def _raise_if_terminal(self):
        if self._terminal_error is not None:
            raise GitLabTransportError(self._terminal_error, kind=KIND_TERMINAL)

    @staticmethod
    def _new_session():
        session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(max_retries=0)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    def close(self):
        close = getattr(self._http_client, "close", None)
        if callable(close):
            close()

    @contextlib.contextmanager
    def protected_tracebacks(self):
        """Report escaping transport errors without interpreter traceback text.

        Interpreter-rendered tracebacks include frames, source lines and
        exception names that can contain a configured credential. Direct
        callers guard transport calls with this context manager so any
        exception escaping the guarded block is written once to stderr as a
        credential-safe summary and the process exits with status 1 instead of
        printing the interpreter traceback. The complete payload, including its
        terminating newline and the join with every earlier guarded emission on
        the stream across transports, is verified against the active credential
        first; a payload that cannot be verified is withheld.
        """
        try:
            yield
        except Exception as error:
            stream = sys.stderr
            payload = self._safe_traceback_payload(error, stream)
            if payload:
                stream.write(payload)
                _GUARDED_EMISSIONS.record(stream, payload, self._token)
            raise SystemExit(1) from None

    def _safe_traceback_payload(self, error, stream):
        """Return a verified stderr summary plus newline, or ``""``."""
        for candidate in self._traceback_payload_candidates(error):
            payload = candidate if candidate.endswith("\n") else candidate + "\n"
            if self._traceback_payload_is_safe(stream, payload):
                return payload
        return ""

    def _traceback_payload_candidates(self, error):
        kind = getattr(error, "kind", None)
        summary = f"{type(error).__name__}: {error}"
        if kind:
            summary = f"{summary} (failure kind: {kind})"
        candidates = []
        redacted = redact_text(summary, [self._token])
        if redacted:
            candidates.append(redacted)
        if kind:
            fallback = self._safe_diagnostic(summary, kind)
            if fallback and fallback not in candidates:
                candidates.append(fallback)
            wordings = _KIND_FALLBACK_WORDINGS.get(kind, ())
        else:
            wordings = _GENERIC_FALLBACK_WORDINGS
        for wording in wordings:
            if wording not in candidates:
                candidates.append(wording)
        return candidates

    def _traceback_payload_is_safe(self, stream, payload):
        if not is_redactable_secret(self._token):
            return True
        if self._token in payload:
            return False
        return all(
            self._token not in tail + payload
            for tail in _GUARDED_EMISSIONS.tail_contexts(stream)
        )

    def _headers(self):
        return {"PRIVATE-TOKEN": self._token}

    def _sanitize(self, message):
        text = str(message)
        if not is_redactable_secret(self._token):
            return text
        redacted = redact_text(text, [self._token])
        if redacted is not None:
            return redacted
        for candidate in _SANITIZED_FALLBACK_MESSAGES:
            if self._token not in candidate:
                return candidate
        return ""

    def _safe_diagnostic(self, message, kind):
        """Use a verified reason-specific fallback if redaction is exhausted."""
        text = str(message)
        redacted = redact_text(text, [self._token])
        if redacted is not None:
            return redacted
        for candidate in _KIND_FALLBACK_WORDINGS.get(kind, ()):
            if not is_redactable_secret(self._token) or self._token not in candidate:
                return candidate
        return self._sanitize(text)

    def _resolve(self, url):
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return urllib.parse.urljoin(f"{self.instance_url}/", url.lstrip("/"))

    def _validate_origin(self, url, context):
        parsed = urllib.parse.urlsplit(url)
        origin = (parsed.scheme.lower(), parsed.netloc.lower())
        if origin != self.origin:
            raise GitLabReadFailure(
                f"Could not fetch {context}: refused off-origin URL "
                f"'{parsed.scheme}://{parsed.netloc}'",
                kind=KIND_CONTINUATION,
            )
        return url

    @staticmethod
    def _retry_after_header(headers):
        if not headers:
            return None
        for key, value in headers.items():
            if str(key).strip().lower() == "retry-after":
                return value
        return None

    def _parse_retry_after(self, value):
        """Return a usable delay in seconds, or None when it cannot be honored."""
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        try:
            seconds = float(text)
        except ValueError:
            try:
                moment = email.utils.parsedate_to_datetime(text)
            except (TypeError, ValueError, IndexError, OverflowError):
                return None
            if moment is None:
                return None
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=datetime.timezone.utc)
            try:
                seconds = moment.timestamp() - self._wall_clock()
            except (OverflowError, OSError, ValueError):
                return None
            if math.isnan(seconds) or math.isinf(seconds):
                return None
            if seconds < 0:
                return 0.0
            return seconds
        if math.isnan(seconds) or math.isinf(seconds) or seconds < 0:
            return None
        return seconds

    def _request(self, url, params, timeout, context):
        self._raise_if_terminal()
        target = self._validate_origin(self._resolve(url), context)
        retried = False
        while True:
            self._gate.acquire()
            try:
                response = self._http_client.get(
                    target,
                    headers=self._headers(),
                    params=params,
                    timeout=timeout or self._timeout,
                    allow_redirects=False,
                )
            except requests.exceptions.RequestException as error:
                raise GitLabTransportError(
                    f"Could not fetch {context}: {error}",
                    kind=KIND_HTTP,
                ) from error
            status = getattr(response, "status_code", 200)
            if 300 <= status < 400:
                raise GitLabReadFailure(
                    f"Could not fetch {context}: unexpected HTTP {status} "
                    "redirect; refusing to follow",
                    kind=KIND_CONTINUATION,
                )
            if status == 429:
                if retried:
                    self._stop_terminal(
                        context,
                        _TERMINAL_STOP_WORDINGS["repeated throttle"],
                    )
                headers = getattr(response, "headers", None) or {}
                delay = self._parse_retry_after(self._retry_after_header(headers))
                if delay is None:
                    self._stop_terminal(
                        context,
                        _TERMINAL_STOP_WORDINGS["unusable retry delay"],
                    )
                if delay > self._max_retry_delay:
                    self._stop_terminal(
                        context,
                        _TERMINAL_STOP_WORDINGS["retry delay exceeds cap"],
                    )
                if delay > 0:
                    self._sleeper(delay)
                retried = True
                continue
            if status >= 400:
                message = f"Could not fetch {context}: HTTP {status}"
                safe_message = self._sanitize(message)
                if safe_message in _SANITIZED_FALLBACK_MESSAGES:
                    alternative = f"Request failed (status {status}); {safe_message}"
                    if (
                        not is_redactable_secret(self._token)
                        or self._token not in alternative
                    ):
                        safe_message = alternative
                raise GitLabTransportError(safe_message, kind=KIND_HTTP)
            return response

    @staticmethod
    def _decode_json(response, context):
        try:
            return response.json()
        except (ValueError, TypeError) as error:
            raise GitLabReadFailure(
                f"Could not fetch {context}: invalid JSON response",
                kind=KIND_INVALID_JSON,
            ) from error

    @staticmethod
    def _params_to_pairs(params):
        pairs = []
        if not params:
            return pairs
        items = params.items() if isinstance(params, dict) else params
        for key, value in items:
            if value is None:
                continue
            if isinstance(value, (list, tuple)):
                for item in value:
                    pairs.append((str(key), str(item)))
            else:
                pairs.append((str(key), str(value)))
        return pairs

    @staticmethod
    def _canonical_netloc(scheme, netloc):
        value = netloc.lower()
        if scheme == "http" and value.endswith(":80"):
            return value[:-3]
        if scheme == "https" and value.endswith(":443"):
            return value[:-4]
        return value

    @classmethod
    def _canonical_target(cls, url, params=None):
        parsed = urllib.parse.urlsplit(url)
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        pairs.extend(cls._params_to_pairs(params))
        if not any(key == "page" for key, _ in pairs):
            pairs.append(("page", "1"))
        scheme = parsed.scheme.lower()
        netloc = cls._canonical_netloc(scheme, parsed.netloc)
        query = urllib.parse.urlencode(sorted(pairs))
        return (scheme, netloc, parsed.path or "/", query)

    @staticmethod
    def _resolve_next(current_url, next_link, context):
        if not isinstance(next_link, str) or not next_link.strip():
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link is malformed",
                kind=KIND_CONTINUATION,
            )
        try:
            resolved = urllib.parse.urljoin(current_url, next_link.strip())
            parsed = urllib.parse.urlsplit(resolved)
        except ValueError as error:
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link is malformed",
                kind=KIND_CONTINUATION,
            ) from error
        return resolved, parsed

    @staticmethod
    def _link_malformed(context):
        return GitLabReadFailure(
            f"Could not fetch {context}: pagination links are malformed",
            kind=KIND_CONTINUATION,
        )

    @staticmethod
    def _split_link_parameters(text, context):
        parts = []
        start = 0
        in_quotes = False
        escaped = False
        for index, char in enumerate(text):
            if escaped:
                escaped = False
                continue
            if in_quotes and char == "\\":
                escaped = True
                continue
            if char == '"':
                in_quotes = not in_quotes
                continue
            if in_quotes:
                continue
            if char == ";":
                parts.append(text[start:index])
                start = index + 1
        if in_quotes:
            raise GitLabTransport._link_malformed(context)
        parts.append(text[start:])
        return parts

    @staticmethod
    def _parse_link_header(raw_link, context):
        entries = []
        start = 0
        in_quotes = False
        escaped = False
        in_angle = False
        for index, char in enumerate(raw_link):
            if escaped:
                escaped = False
                continue
            if in_quotes and char == "\\":
                escaped = True
                continue
            if char == '"':
                in_quotes = not in_quotes
                continue
            if in_quotes:
                continue
            if char == "<":
                in_angle = True
            elif char == ">":
                in_angle = False
            elif char == "," and not in_angle:
                entries.append(raw_link[start:index])
                start = index + 1
        if in_quotes or in_angle:
            raise GitLabTransport._link_malformed(context)
        entries.append(raw_link[start:])
        parsed = []
        for entry in entries:
            entry = entry.strip()
            if not entry:
                continue
            if not entry.startswith("<"):
                raise GitLabTransport._link_malformed(context)
            closing = entry.find(">")
            if closing == -1:
                raise GitLabTransport._link_malformed(context)
            info = {"url": entry[1:closing].strip()}
            rest = entry[closing + 1 :].strip()
            if rest:
                if not rest.startswith(";"):
                    raise GitLabTransport._link_malformed(context)
                for parameter in GitLabTransport._split_link_parameters(
                    rest[1:], context
                ):
                    parameter = parameter.strip()
                    if not parameter:
                        continue
                    if "=" not in parameter:
                        raise GitLabTransport._link_malformed(context)
                    key, value = parameter.split("=", 1)
                    key = key.strip().lower()
                    if not key or key in info:
                        raise GitLabTransport._link_malformed(context)
                    value = value.strip()
                    if value.startswith('"'):
                        if len(value) < 2 or not value.endswith('"'):
                            raise GitLabTransport._link_malformed(context)
                        value = re.sub(r"\\(.)", r"\1", value[1:-1])
                    info[key] = value
            parsed.append(info)
        return parsed

    @staticmethod
    def _raw_next_link(response, context):
        headers = getattr(response, "headers", None)
        raw_link = None
        if isinstance(headers, dict):
            raw_link = headers.get("Link")
            if raw_link is None:
                raw_link = headers.get("link")
        elif headers is not None and hasattr(headers, "get"):
            raw_link = headers.get("Link")
            if raw_link is None:
                raw_link = headers.get("link")
        if not isinstance(raw_link, str) or not raw_link.strip():
            return False, None
        parsed_links = GitLabTransport._parse_link_header(raw_link, context)
        candidates = []
        for entry in parsed_links:
            if not isinstance(entry, dict):
                raise GitLabReadFailure(
                    f"Could not fetch {context}: pagination links are malformed",
                    kind=KIND_CONTINUATION,
                )
            relation = entry.get("rel")
            if isinstance(relation, str) and "next" in relation.lower().split():
                candidates.append(entry)
        if len(candidates) > 1:
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link is ambiguous",
                kind=KIND_CONTINUATION,
            )
        if not candidates:
            return True, None
        next_link = candidates[0].get("url")
        if not isinstance(next_link, str) or not next_link.strip():
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link is malformed",
                kind=KIND_CONTINUATION,
            )
        return True, candidates[0]

    @staticmethod
    def _validate_anchor(anchor, current_url, context):
        if not isinstance(anchor, str) or not anchor.strip():
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link has an "
                "invalid anchor context",
                kind=KIND_CONTINUATION,
            )
        try:
            resolved = urllib.parse.urlsplit(
                urllib.parse.urljoin(current_url, anchor.strip())
            )
            current = urllib.parse.urlsplit(current_url)
        except ValueError as error:
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link anchor is "
                "malformed",
                kind=KIND_CONTINUATION,
            ) from error

        def normalize_query(query):
            def normalize_escape(match):
                value = int(match.group(1), 16)
                character = chr(value)
                if (
                    character
                    in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
                ):
                    return character
                return "%" + match.group(1).upper()

            return re.sub(r"%([0-9A-Fa-f]{2})", normalize_escape, query)

        def signature(parts):
            scheme = parts.scheme.lower()
            return (
                scheme,
                GitLabTransport._canonical_netloc(scheme, parts.netloc),
                parts.path or "/",
                normalize_query(parts.query),
                parts.fragment,
            )

        if signature(resolved) != signature(current):
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link anchor does "
                "not match the request context",
                kind=KIND_CONTINUATION,
            )

    @staticmethod
    def _next_link_info(links, context):
        candidates = []
        for relation, info in links.items():
            tokens = set()
            if isinstance(relation, str):
                tokens.update(token.lower() for token in relation.split())
            if isinstance(info, dict):
                inner_relation = info.get("rel")
                if isinstance(inner_relation, str):
                    tokens.update(token.lower() for token in inner_relation.split())
            if "next" in tokens:
                candidates.append(info)
        if not candidates:
            return None
        if len(candidates) > 1:
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link is malformed",
                kind=KIND_CONTINUATION,
            )
        next_info = candidates[0]
        if not isinstance(next_info, dict):
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link is malformed",
                kind=KIND_CONTINUATION,
            )
        return next_info

    @staticmethod
    def _validate_page_position(value, context):
        if not isinstance(value, str) or re.fullmatch(r"[0-9]+", value) is None:
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link has an "
                "invalid page position",
                kind=KIND_CONTINUATION,
            )
        normalized = value.lstrip("0")
        if not normalized:
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link has an "
                "invalid page position",
                kind=KIND_CONTINUATION,
            )
        maximum = str(MAX_PAGE_POSITION)
        if len(normalized) > len(maximum) or (
            len(normalized) == len(maximum) and normalized > maximum
        ):
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination next link has an "
                "unsafe page position",
                kind=KIND_CONTINUATION,
            )
        return value

    @_protect_diagnostics
    def get_json(self, url, params=None, timeout=None, context="GitLab data"):
        self._raise_if_terminal()
        response = self._request(url, params, timeout, context)
        data = self._decode_json(response, context)
        if not isinstance(data, dict):
            raise GitLabReadFailure(
                f"Could not fetch {context}: expected an object response",
                kind=KIND_WRONG_SHAPE,
            )
        return data

    @_protect_diagnostics
    def get_list_page(self, url, params=None, timeout=None, context="GitLab data"):
        """Read one JSON-list page without following continuation links."""
        self._raise_if_terminal()
        current_url = self._validate_origin(self._resolve(url), context)
        response = self._request(current_url, params, timeout, context)
        page = self._decode_json(response, context)
        if not isinstance(page, list):
            raise GitLabReadFailure(
                f"Could not fetch {context}: expected a list response",
                kind=KIND_WRONG_SHAPE,
            )
        if page:
            return page
        has_raw_link, next_info = self._raw_next_link(response, context)
        if has_raw_link:
            if next_info is not None:
                raise GitLabReadFailure(
                    f"Could not fetch {context}: an empty page still advertises "
                    "a pagination continuation",
                    kind=KIND_CONTINUATION,
                )
            return page
        raw_links = getattr(response, "links", None)
        if not raw_links:
            return page
        if not isinstance(raw_links, dict):
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination links are malformed",
                kind=KIND_CONTINUATION,
            )
        next_info = self._next_link_info(raw_links, context)
        if next_info is not None:
            raise GitLabReadFailure(
                f"Could not fetch {context}: an empty page still advertises a "
                "pagination continuation",
                kind=KIND_CONTINUATION,
            )
        return page

    @_protect_diagnostics
    def get_paginated(self, url, params=None, timeout=None, context="GitLab data"):
        """Follow same-origin next links explicitly, detecting cycles."""
        self._raise_if_terminal()
        items = []
        seen = set()
        current_url = self._validate_origin(self._resolve(url), context)
        original_parsed = urllib.parse.urlsplit(current_url)
        original_path = original_parsed.path
        original_pairs = [
            pair for pair in self._params_to_pairs(params) if pair[0] != "page"
        ]
        original_filter_map = dict(original_pairs)
        initial_page_pairs = [
            pair
            for pair in (
                urllib.parse.parse_qsl(original_parsed.query, keep_blank_values=True)
                + self._params_to_pairs(params)
            )
            if pair[0] == "page"
        ]
        if len(initial_page_pairs) > 1:
            raise GitLabReadFailure(
                f"Could not fetch {context}: pagination page position is duplicated",
                kind=KIND_CONTINUATION,
            )
        current_page = (
            int(self._validate_page_position(initial_page_pairs[0][1], context))
            if initial_page_pairs
            else 1
        )
        current_params = params
        while current_url:
            self._raise_if_terminal()
            canonical = self._canonical_target(current_url, current_params)
            if canonical in seen:
                raise GitLabReadFailure(
                    f"Could not fetch {context}: pagination loop detected",
                    kind=KIND_CONTINUATION,
                )
            seen.add(canonical)
            response = self._request(current_url, current_params, timeout, context)
            page = self._decode_json(response, context)
            if not isinstance(page, list):
                raise GitLabReadFailure(
                    f"Could not fetch {context}: expected a list response",
                    kind=KIND_WRONG_SHAPE,
                )
            items.extend(page)
            has_raw_link, next_info = self._raw_next_link(response, context)
            if has_raw_link:
                if next_info is None:
                    break
            else:
                raw_links = getattr(response, "links", None)
                if not raw_links:
                    links = {}
                elif isinstance(raw_links, dict):
                    links = raw_links
                else:
                    raise GitLabReadFailure(
                        f"Could not fetch {context}: pagination links are malformed",
                        kind=KIND_CONTINUATION,
                    )
                next_info = self._next_link_info(links, context)
                if next_info is None:
                    break
            if "anchor" in next_info:
                effective_url = (
                    requests.Request("GET", current_url, params=current_params)
                    .prepare()
                    .url
                )
                self._validate_anchor(next_info.get("anchor"), effective_url, context)
            next_link = next_info.get("url")
            if not isinstance(next_link, str) or not next_link.strip():
                raise GitLabReadFailure(
                    f"Could not fetch {context}: pagination next link is malformed",
                    kind=KIND_CONTINUATION,
                )
            _, parsed = self._resolve_next(current_url, next_link, context)
            scheme = parsed.scheme.lower()
            netloc = parsed.netloc.lower()
            if (scheme, netloc) != self.origin:
                raise GitLabReadFailure(
                    f"Could not fetch {context}: refused off-origin URL "
                    f"'{parsed.scheme}://{parsed.netloc}'",
                    kind=KIND_CONTINUATION,
                )
            if parsed.path != original_path:
                raise GitLabReadFailure(
                    f"Could not fetch {context}: pagination next link changed "
                    "the request route",
                    kind=KIND_CONTINUATION,
                )
            try:
                next_pairs = urllib.parse.parse_qsl(
                    parsed.query, keep_blank_values=True
                )
            except ValueError as error:
                raise GitLabReadFailure(
                    f"Could not fetch {context}: pagination next link is " "malformed",
                    kind=KIND_CONTINUATION,
                ) from error
            keys = [key for key, _ in next_pairs]
            if len(keys) != len(set(keys)):
                raise GitLabReadFailure(
                    f"Could not fetch {context}: pagination next link contains "
                    "duplicate query parameters",
                    kind=KIND_CONTINUATION,
                )
            merged_filters = dict(original_pairs)
            position_pairs = []
            next_page = None
            for key, value in next_pairs:
                if key == "page":
                    validated = self._validate_page_position(value, context)
                    candidate = int(validated)
                    if candidate <= current_page:
                        raise GitLabReadFailure(
                            f"Could not fetch {context}: pagination loop or "
                            "next link does not advance the page position",
                            kind=KIND_CONTINUATION,
                        )
                    next_page = candidate
                    position_pairs.append((key, validated))
                elif key in original_filter_map:
                    if str(value) != str(original_filter_map[key]):
                        raise GitLabReadFailure(
                            f"Could not fetch {context}: pagination next link "
                            "changed filter bounds",
                            kind=KIND_CONTINUATION,
                        )
                    merged_filters[key] = value
                else:
                    raise GitLabReadFailure(
                        f"Could not fetch {context}: pagination next link "
                        "added an unexpected filter",
                        kind=KIND_CONTINUATION,
                    )
            if next_page is None:
                raise GitLabReadFailure(
                    f"Could not fetch {context}: pagination next link has no "
                    "page position",
                    kind=KIND_CONTINUATION,
                )
            query_pairs = list(merged_filters.items()) + position_pairs
            query = urllib.parse.urlencode(query_pairs)
            current_url = urllib.parse.urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, query, "")
            )
            current_page = next_page
            current_params = None
        return items
