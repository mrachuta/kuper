"""Governed, read-only HTTP transport for GitLab API access.

Every GitLab request in a reporting run must pass through one instance of this
class so that the rolling request-rate ceiling, origin checks and explicit
request/retry handling apply to profile lookups, pagination, comparison reads
and optional diffs alike. Only GET requests are supported.
"""

import collections
import datetime
import email.utils
import math
import time
import urllib.parse

import requests
import requests.adapters

RATE_LIMIT_REQUESTS = 3
RATE_LIMIT_WINDOW_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = 20

_REDACTION_MARKERS = (
    "***",
    "[REDACTED]",
    "REDACTED",
    "###",
    "HIDDEN",
    "MASKED",
    "xxxx",
    "____",
    "%%%%",
)


def redaction_marker(secret):
    """Return a marker that does not contain or overlap the credential."""
    text = str(secret)
    for marker in _REDACTION_MARKERS:
        if text in marker:
            continue
        if marker == "***" and "*" in text:
            continue
        return marker
    for code in range(0xE000, 0xF900):
        symbol = chr(code)
        if symbol not in text:
            return symbol * 3
    return "[REDACTED]"


def redact_secret_value(text, secret):
    """Replace a credential with a marker that cannot overlap it.

    The default ``***`` marker is skipped whenever the credential contains an
    asterisk, and every candidate is verified not to recreate the credential
    after substitution.
    """
    value = str(text)
    if not isinstance(secret, str) or not secret.strip():
        return value
    if secret not in value:
        return value
    for marker in _REDACTION_MARKERS:
        if secret in marker:
            continue
        if marker == "***" and "*" in secret:
            continue
        replaced = value.replace(secret, marker)
        if secret not in replaced:
            return replaced
    for code in range(0xE000, 0xF900):
        symbol = chr(code)
        if symbol in secret:
            continue
        replaced = value.replace(secret, symbol * 3)
        if secret not in replaced:
            return replaced
    return value.replace(secret, "[REDACTED]")


class GitLabTransportError(RuntimeError):
    """Raised when a governed GitLab read cannot complete safely."""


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
        self._gate = gate or RollingRateGate(
            clock, sleeper, RATE_LIMIT_REQUESTS, RATE_LIMIT_WINDOW_SECONDS
        )
        self._http_client = http_client or self._new_session()

    @property
    def terminal_error(self):
        """Return the latched terminal-stop message, or None while healthy."""
        return self._terminal_error

    def _stop_terminal(self, message):
        self._terminal_error = message
        raise GitLabTransportError(message)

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

    def _headers(self):
        return {"PRIVATE-TOKEN": self._token}

    def _sanitize(self, message):
        text = str(message)
        if self._token:
            text = redact_secret_value(text, self._token)
        return text

    def _resolve(self, url):
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return urllib.parse.urljoin(f"{self.instance_url}/", url.lstrip("/"))

    def _validate_origin(self, url, context):
        parsed = urllib.parse.urlsplit(url)
        origin = (parsed.scheme.lower(), parsed.netloc.lower())
        if origin != self.origin:
            raise GitLabTransportError(
                f"Could not fetch {context}: refused off-origin URL "
                f"'{parsed.scheme}://{parsed.netloc}'"
            )
        return url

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
            except (TypeError, ValueError):
                return None
            if moment is None:
                return None
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=datetime.timezone.utc)
            seconds = moment.timestamp() - self._wall_clock()
            if seconds < 0:
                return 0.0
            return seconds
        if seconds < 0 or math.isnan(seconds) or seconds == float("inf"):
            return None
        return seconds

    def _request(self, url, params, timeout, context):
        if self._terminal_error is not None:
            raise GitLabTransportError(self._terminal_error)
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
                    f"Could not fetch {context}: {self._sanitize(error)}"
                ) from error
            status = getattr(response, "status_code", 200)
            if 300 <= status < 400:
                raise GitLabTransportError(
                    f"Could not fetch {context}: unexpected HTTP {status} "
                    "redirect; refusing to follow"
                )
            if status == 429:
                if retried:
                    self._stop_terminal(
                        f"Could not fetch {context}: throttled again after one retry"
                    )
                headers = getattr(response, "headers", None) or {}
                delay = self._parse_retry_after(headers.get("Retry-After"))
                if delay is None:
                    self._stop_terminal(
                        f"Could not fetch {context}: throttled without a usable "
                        "retry delay"
                    )
                if delay > self._max_retry_delay:
                    self._stop_terminal(
                        f"Could not fetch {context}: cannot honor retry delay of "
                        f"{delay:.0f}s"
                    )
                if delay > 0:
                    self._sleeper(delay)
                retried = True
                continue
            if status >= 400:
                raise GitLabTransportError(f"Could not fetch {context}: HTTP {status}")
            return response

    @staticmethod
    def _decode_json(response, context):
        try:
            return response.json()
        except (ValueError, TypeError) as error:
            raise GitLabTransportError(
                f"Could not parse {context} response: {error}"
            ) from error

    def get_json(self, url, params=None, timeout=None, context="GitLab data"):
        response = self._request(url, params, timeout, context)
        return self._decode_json(response, context)

    def get_paginated(self, url, params=None, timeout=None, context="GitLab data"):
        """Follow same-origin next links explicitly, detecting cycles."""
        items = []
        seen = set()
        current_url = self._resolve(url)
        current_params = params
        while current_url:
            if current_url in seen:
                raise GitLabTransportError(
                    f"Could not fetch {context}: pagination loop detected"
                )
            seen.add(current_url)
            response = self._request(current_url, current_params, timeout, context)
            page = self._decode_json(response, context)
            if not isinstance(page, list):
                raise GitLabTransportError(
                    f"Could not fetch {context}: expected a list response"
                )
            items.extend(page)
            links = getattr(response, "links", None) or {}
            next_link = (links.get("next") or {}).get("url")
            if next_link:
                current_url = self._validate_origin(self._resolve(next_link), context)
            else:
                current_url = None
            current_params = None
        return items
