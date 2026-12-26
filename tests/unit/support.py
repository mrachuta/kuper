"""Small shared fakes for offline unit tests of the KUPer collector."""

import datetime
import json
import re
from urllib.parse import parse_qs, quote, unquote, urlparse

import requests

from kuper import cli as kuper_cli
from kuper import gitlab_activity as kuper
from kuper.gitlab_transport import GitLabTransport

UTC = datetime.timezone.utc
DEFAULT_USER = {"email": "dev@example.com", "username": "devuser"}


def patch_redaction_markers(
    monkeypatch, named=(), private_start=0xE000, private_end=0xE000
):
    """Force redaction marker exhaustion deterministically for a test."""
    from kuper import redaction

    monkeypatch.setattr(redaction, "NAMED_MARKERS", named)
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", private_start)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", private_end)


def install_cli_service(
    monkeypatch, result, token="t1", user=None, config=None, collector=None
):
    """Stub the CLI service seam while leaving CLI rendering real."""
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_config",
        lambda self, path=None: (
            config
            if config is not None
            else {"token": token, "excludes": [], "author_emails": []}
        ),
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "create_transport",
        lambda self, instance, token: object(),
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_current_user",
        lambda self, instance, token, transport=None: (
            user if user is not None else dict(DEFAULT_USER)
        ),
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_gitlab_commits",
        collector or (lambda self, *args, **kwargs: result),
    )


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def wall(self):
        return 1_700_000_000.0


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


class DecodeErrorResponse(FakeResponse):
    """A response whose JSON decoder fails with parser text that must not leak."""

    def __init__(self, detail="parser excerpt secret-token <b>markup</b>"):
        super().__init__({})
        self.detail = detail

    def json(self):
        raise ValueError(self.detail)


class NullJsonResponse(FakeResponse):
    """A response whose body is valid JSON ``null``."""

    def __init__(self, status_code=200, links=None, headers=None):
        super().__init__({}, status_code=status_code, links=links, headers=headers)
        self.payload = None

    def json(self):
        return None


def make_real_response(
    payload,
    link_header=None,
    status_code=200,
    url="https://gitlab.example/api/v4/items",
):
    """A real requests.Response with JSON content and an optional Link header."""
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(payload).encode("utf-8")
    response.encoding = "utf-8"
    response.headers["Content-Type"] = "application/json"
    if link_header:
        response.headers["Link"] = link_header
    response.url = url
    return response


_UNSET = object()


def make_commit(
    sha,
    email="dev@example.com",
    message=None,
    short_id=None,
    created_at="2026-11-30T10:00:00Z",
    parent_ids=None,
    web_url=None,
    committer_email=_UNSET,
):
    commit = {
        "id": sha,
        "short_id": short_id or sha[:8],
        "author_email": email,
        "author_name": "Dev",
        "created_at": created_at,
        "committed_date": created_at,
        "web_url": web_url or f"https://gitlab.example/team/repo/-/commit/{sha}",
        "message": message or f"Commit {sha[:8]}",
        "title": (message or f"Commit {sha[:8]}").splitlines()[0],
        "parent_ids": parent_ids or [],
    }
    if committer_email is not _UNSET:
        commit["committer_email"] = committer_email
    return commit


def make_push_event(
    pid,
    branch,
    before,
    after,
    at,
    action="pushed",
    event_id=None,
    ref_type="branch",
    ref=None,
    commit_count=1,
    action_name=None,
    omit_commit_from=False,
    omit_commit_count=False,
):
    if ref is None:
        ref = f"refs/heads/{branch}" if branch is not None else None
    push_data = {
        "action": action,
        "ref": ref,
        "ref_type": ref_type,
        "commit_to": after,
    }
    if not omit_commit_from:
        push_data["commit_from"] = before
    if not omit_commit_count:
        push_data["commit_count"] = commit_count
    if action_name is None:
        action_name = (
            "pushed new"
            if action == "created"
            else ("deleted" if action == "removed" else "pushed to")
        )
    return {
        "id": event_id if event_id is not None else pid * 1000,
        "action_name": action_name,
        "project_id": pid,
        "created_at": at,
        "push_data": push_data,
    }


class RecordingClient:
    """Fake requests client: answers from a handler and records every call."""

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


def make_gitlab_transport(clock, handler, token="secret-token", **kwargs):
    client = RecordingClient(handler, clock)
    transport = GitLabTransport(
        "https://gitlab.example",
        token,
        http_client=client,
        clock=clock.monotonic,
        sleeper=clock.sleep,
        **kwargs,
    )
    return transport, client


class FakeGitLab:
    """Routable fake GitLab read API with request recording."""

    def __init__(self, clock=None):
        self.clock = clock or FakeClock()
        self.user = {"id": 7, "email": "dev@example.com", "username": "devuser"}
        self.events = []
        self.projects = {}
        self.merge_requests = {}
        self.commit_mrs = {}
        self.merge_request_details = {}
        self.merge_request_detail_reads = []
        self.ranges = {}
        self.range_sequences = {}
        self.range_calls = []
        self.reverse_ranges = {}
        self.reverse_range_calls = []
        self.unsupported_range = False
        self.diffs = {}
        self.diff_sequences = {}
        self.diff_calls = []
        self.commits = {}
        self.commit_reads = []
        self.sequences = {}
        self.overrides = {}
        self.calls = []

    def add_project(self, pid, path, default_branch="main"):
        self.projects[str(pid)] = {
            "id": pid,
            "path_with_namespace": path,
            "default_branch": default_branch,
        }

    def add_range(self, pid, before, after, commits, failure=None):
        value = failure if failure is not None else commits
        self.ranges[(str(pid), before, after)] = value

    def add_reverse_range(self, pid, after, before, commits=None, failure=None):
        value = failure if failure is not None else commits
        if commits is None and failure is None:
            value = []
        self.reverse_ranges[(str(pid), after, before)] = value

    def add_commit_mr(self, pid, sha, mr):
        self.commit_mrs.setdefault((str(pid), sha), []).append(mr)
        return mr

    def add_merge_request_detail(self, path, iid, value):
        self.merge_request_details[(str(path), int(iid))] = value
        return value

    def add_mr(
        self,
        pid,
        iid,
        source_branch,
        target_branch,
        sha=None,
        merge_commit_sha=None,
        squash_commit_sha=None,
        commits=None,
    ):
        mr = {
            "iid": iid,
            "source_branch": source_branch,
            "target_branch": target_branch,
            "sha": sha,
            "merge_commit_sha": merge_commit_sha,
            "squash_commit_sha": squash_commit_sha,
        }
        self.merge_requests.setdefault(str(pid), []).append(mr)
        associated = [sha, merge_commit_sha, squash_commit_sha]
        associated.extend(
            commit.get("id") for commit in (commits or []) if isinstance(commit, dict)
        )
        for associated_sha in associated:
            if isinstance(associated_sha, str) and associated_sha:
                self.commit_mrs.setdefault((str(pid), associated_sha), []).append(mr)
        return mr

    def add_diff(self, pid, sha, entries):
        self.diffs[(str(pid), sha)] = entries

    def add_diff_sequence(self, pid, sha, responses):
        self.diff_sequences[(str(pid), sha)] = list(responses)

    def add_commit(self, pid, sha, value):
        self.commits[(str(pid), str(sha).lower())] = value
        return value

    def _resolve(self, value, params):
        if isinstance(value, Exception):
            raise value
        if callable(value):
            value = value(params)
        if isinstance(value, (FakeResponse, requests.Response)):
            return value
        if isinstance(value, tuple) and len(value) == 2 and isinstance(value[0], int):
            return FakeResponse(value[1], status_code=value[0])
        return FakeResponse(value)

    def _apply_params(self, key, parts, params):
        if isinstance(key, str):
            return key
        return key(params)

    def handler(self, url, params, calls):
        path = url.split("gitlab.example", 1)[1].split("?", 1)[0]
        query_params = params
        if not query_params:
            parsed_query = parse_qs(urlparse(url).query)
            if parsed_query:
                query_params = {key: values[0] for key, values in parsed_query.items()}
        if path in self.overrides:
            return self._resolve(self.overrides[path], params)
        if path in self.sequences:
            sequence = self.sequences[path]
            if not sequence:
                raise AssertionError(f"Exhausted fake responses for {path}")
            return self._resolve(sequence.pop(0), params)
        if path == "/api/v4/user":
            return FakeResponse(self.user)
        if path == "/api/v4/events":
            return FakeResponse(self.events)
        match = re.match(r"^/api/v4/projects/(\d+)/merge_requests$", path)
        if match:
            return FakeResponse(self.merge_requests.get(match.group(1), []))
        match = re.match(r"^/api/v4/projects/([^/]+)/merge_requests/(\d+)$", path)
        if match:
            raw_project, raw_iid = match.group(1), match.group(2)
            decoded_project = unquote(raw_project)
            if raw_project != quote(decoded_project, safe=""):
                raise AssertionError(
                    "Merge request detail path must be percent-encoded with "
                    f"slashes as %2F, got {raw_project!r}"
                )
            iid = int(raw_iid)
            self.merge_request_detail_reads.append(
                {
                    "raw_project": raw_project,
                    "path": decoded_project,
                    "iid": iid,
                    "params": params,
                }
            )
            key = (decoded_project, iid)
            if key not in self.merge_request_details:
                raise AssertionError(f"No merge request detail configured for {key}")
            return self._resolve(self.merge_request_details[key], params)
        match = re.match(
            r"^/api/v4/projects/(\d+)/repository/commits/([^/]+)/merge_requests$",
            path,
        )
        if match:
            key = (match.group(1), match.group(2))
            if key not in self.commit_mrs:
                return FakeResponse([])
            return self._resolve(self.commit_mrs[key], params)
        match = re.match(r"^/api/v4/projects/(\d+)/repository/commits$", path)
        if match:
            pid = match.group(1)
            ref_name = str((query_params or {}).get("ref_name") or "")
            self.range_calls.append(
                {
                    "pid": pid,
                    "ref_name": ref_name,
                    "params": dict(query_params or {}),
                }
            )
            if ".." not in ref_name:
                raise AssertionError(
                    f"Push-range lookup must use a revision range, got {ref_name!r}"
                )
            before, after = ref_name.split("..", 1)
            if before == after:
                key = (pid, before, after)
                if key in self.range_sequences:
                    sequence = self.range_sequences[key]
                    if not sequence:
                        raise AssertionError(f"Exhausted range responses for {key}")
                    return self._resolve(sequence.pop(0), params)
                if self.unsupported_range:
                    return FakeResponse([make_commit("0" * 40)])
                return FakeResponse([])
            per_page = (query_params or {}).get("per_page")
            if str(per_page) == "1":
                self.reverse_range_calls.append(
                    {
                        "pid": pid,
                        "ref_name": ref_name,
                        "params": dict(query_params or {}),
                    }
                )
                reverse_key = (pid, before, after)
                if reverse_key in self.reverse_ranges:
                    return self._resolve(self.reverse_ranges[reverse_key], params)
                return FakeResponse([])
            key = (pid, before, after)
            if key in self.range_sequences:
                sequence = self.range_sequences[key]
                if not sequence:
                    raise AssertionError(f"Exhausted range responses for {key}")
                return self._resolve(sequence.pop(0), params)
            if key not in self.ranges:
                raise AssertionError(f"No commit range configured for {key}")
            return self._resolve(self.ranges[key], params)
        match = re.match(
            r"^/api/v4/projects/(\d+)/repository/commits/([^/]+)/diff$", path
        )
        if match:
            pid, sha = match.group(1), match.group(2)
            recorded_params = params
            if not recorded_params:
                parsed_query = parse_qs(urlparse(url).query)
                if parsed_query:
                    recorded_params = {
                        key: values[0] for key, values in parsed_query.items()
                    }
            self.diff_calls.append(
                {
                    "pid": pid,
                    "sha": sha,
                    "params": recorded_params,
                }
            )
            key = (pid, sha)
            if key in self.diff_sequences:
                sequence = self.diff_sequences[key]
                if not sequence:
                    raise AssertionError(f"Exhausted diff responses for {key}")
                return self._resolve(sequence.pop(0), params)
            if key in self.diffs:
                return self._resolve(self.diffs[key], params)
            return FakeResponse([])
        match = re.match(r"^/api/v4/projects/(\d+)/repository/commits/([^/]+)$", path)
        if match:
            pid, sha = match.group(1), match.group(2)
            self.commit_reads.append(
                {
                    "pid": pid,
                    "sha": sha,
                    "params": (
                        dict(params) if isinstance(params, dict) else query_params
                    ),
                }
            )
            key = (pid, sha.lower())
            if key not in self.commits:
                return FakeResponse({"message": "404 Not found"}, status_code=404)
            return self._resolve(self.commits[key], params)
        match = re.match(r"^/api/v4/projects/(\d+)$", path)
        if match:
            pid = match.group(1)
            if pid not in self.projects:
                return FakeResponse({"message": "404 Not found"}, status_code=404)
            return FakeResponse(self.projects[pid])
        raise AssertionError(f"Unexpected URL: {url}")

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

    def __getattr__(self, name):
        raise AssertionError(f"Only GET reads are allowed, got {name!r}")

    def paths(self):
        return [
            call["url"].split("gitlab.example", 1)[1].split("?", 1)[0]
            for call in self.calls
        ]


def _resolve_commit(commit):
    if isinstance(commit, Exception):
        raise commit
    if callable(commit):
        return commit({})
    return commit


def make_service(gitlab):
    return kuper.KuperService(
        http_client=gitlab,
        clock=gitlab.clock.monotonic,
        sleeper=gitlab.clock.sleep,
        wall_clock=gitlab.clock.wall,
    )


def run_collect(
    gitlab,
    start="2026-12-22",
    end="2026-12-22",
    now="2026-12-23T00:00:00Z",
    email="dev@example.com",
    excludes=None,
    aliases=None,
    fetch_diffs=False,
):
    service = make_service(gitlab)
    transport = service.create_transport("https://gitlab.example", "tok-test")
    now_dt = datetime.datetime.fromisoformat(now.replace("Z", "+00:00"))
    return service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-test",
        datetime.date.fromisoformat(start) if isinstance(start, str) else start,
        email,
        excludes,
        fetch_diffs,
        end_date=datetime.date.fromisoformat(end) if isinstance(end, str) else end,
        aliases=aliases,
        transport=transport,
        run_started_at=now_dt,
    )
