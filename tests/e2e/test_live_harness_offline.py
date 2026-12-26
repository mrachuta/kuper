"""Offline safety and fault regressions for the live E2E harness."""

from __future__ import annotations

import datetime
import html
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import kuper_live_harness as h
import pytest
import requests
import yaml

REPO_ROOT = h.REPO_ROOT
SRC_DIR = REPO_ROOT / "src"
TEST_FILE = REPO_ROOT / "tests" / "e2e" / "test_kuper_e2e.py"
TOKEN_A = "primary-live-token-value-9381"
TOKEN_B = "setup-live-token-value-4712"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += float(seconds)


class _NoPacing:
    def wait(self) -> None:
        return


class FakeApi:
    def __init__(
        self,
        *,
        origin: str = h.GITLAB_ORIGIN,
        project_id: int = 77,
        path: str = h.SANDBOX_PATH,
        user: dict | None = None,
        by_path: dict | None = None,
        by_id: dict | None = None,
        error: Exception | None = None,
    ) -> None:
        self.origin = origin
        self.project_id = project_id
        self.path = path
        self.user = user or {
            "id": 1,
            "email": "dev@example.com",
            "username": "dev",
        }
        self.by_path = by_path
        self.by_id = by_id
        self.error = error
        self.calls: list[tuple[str, object]] = []

    def _project(self) -> dict:
        return {"id": self.project_id, "path_with_namespace": self.path}

    def get_project_by_path(self, path: str) -> dict:
        self.calls.append(("project_by_path", path))
        if self.error:
            raise self.error
        if self.by_path is not None:
            return dict(self.by_path)
        return self._project()

    def get_project_by_id(self, project_id: int) -> dict:
        self.calls.append(("project_by_id", project_id))
        if self.error:
            raise self.error
        if self.by_id is not None:
            return dict(self.by_id)
        return self._project()

    def get_user(self) -> dict:
        self.calls.append(("user", None))
        if self.error:
            raise self.error
        return dict(self.user)


class RestResponse:
    def __init__(
        self,
        status_code: int,
        body=None,
        *,
        url: str = "https://gitlab.com/api/v4/user",
        headers: dict | None = None,
        json_error: bool = False,
    ) -> None:
        self.status_code = status_code
        self.url = url
        self.body = body
        self.headers = headers or {}
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self.body


class FakeBackend:
    def __init__(self) -> None:
        self.refs: dict[str, str] = {}
        self.mrs: dict[int, dict] = {}
        self.calls: list[tuple] = []
        self.failures: dict[str, list[Exception | None]] = {}
        self.reconcile: dict[str, object] = {}

    def fail_next(self, method: str, error: Exception | None) -> None:
        self.failures.setdefault(method, []).append(error)

    def _check(self, method: str) -> None:
        queue = self.failures.get(method)
        if queue:
            error = queue.pop(0)
            if error is not None:
                raise error

    def reconcile_intent(self, intent: h.SandboxIntent):
        self.calls.append(("reconcile_intent", intent.intent_id))
        self._check("reconcile_intent")
        result = self.reconcile.get(intent.intent_id)
        if callable(result):
            result = result(intent)
        if result is None:
            raise RuntimeError("reconcile unavailable")
        return result

    def get_merge_request(self, iid: int):
        self.calls.append(("get_merge_request", iid))
        self._check("get_merge_request")
        data = self.mrs.get(iid)
        return dict(data) if data is not None else None

    def close_merge_request(self, iid: int) -> None:
        self.calls.append(("close_merge_request", iid))
        self._check("close_merge_request")
        if iid in self.mrs:
            self.mrs[iid]["state"] = "closed"

    def ref_exists(self, ref: str) -> bool:
        self.calls.append(("ref_exists", ref))
        self._check("ref_exists")
        return ref in self.refs

    def delete_ref(self, ref: str) -> None:
        self.calls.append(("delete_ref", ref))
        self._check("delete_ref")
        self.refs.pop(ref, None)


def _sandbox_env(tmp_path: Path, **overrides: str | None) -> dict[str, str]:
    env: dict[str, str | None] = {
        h.OPT_IN_ENV: "1",
        h.READONLY_TOKEN_KEY: TOKEN_A,
        "API_E2E_TEST_SA_TOKEN": TOKEN_B,
        h.SANDBOX_PROJECT_ENV: h.SANDBOX_PATH,
        h.SANDBOX_PROJECT_ID_ENV: "77",
        h.AUTHOR_EMAIL_ENV: "alias@example.com",
    }
    env.update(overrides)
    return {key: value for key, value in env.items() if value is not None}


def _missing_dotenv(tmp_path: Path) -> Path:
    return tmp_path / "missing.env"


def _own_branch(
    ledger: h.SandboxLedger, ref: str, *, head: str = "a" * 40
) -> h.SandboxResource:
    intent = ledger.record_intent("create_ref", ref=ref, expected_result=head)
    ledger.mark_submitted(intent)
    ledger.set_outcome(intent, "confirmed")
    return ledger.claim_branch(
        ref,
        intent_id=intent.intent_id,
        ownership_evidence="created and confirmed for this run",
        head=head,
    )


def _own_mr(
    ledger: h.SandboxLedger,
    iid: int,
    *,
    marker: str = "marker-1",
    source: str,
    target: str,
) -> h.SandboxResource:
    intent = ledger.record_intent(
        "create_mr", source_branch=source, target_branch=target, marker=marker
    )
    ledger.mark_submitted(intent)
    ledger.set_outcome(intent, "confirmed")
    return ledger.claim_mr(
        iid,
        intent_id=intent.intent_id,
        ownership_evidence="observed marker on created merge request",
        marker=marker,
        source_branch=source,
        target_branch=target,
        state="opened",
    )


def _ledger(run_id: str = "run1") -> h.SandboxLedger:
    return h.SandboxLedger(run_id=run_id, case_id="case1", project_id=77)


# --- T002/T003: opt-in gate without credential or I/O access -----------------


def test_opt_in_gate_requires_exact_process_value(monkeypatch):
    for bad in (None, "", "true", "0", " 1", "1 "):
        env = {} if bad is None else {h.OPT_IN_ENV: bad}
        with pytest.raises(h.LiveSkip):
            h.authorize_opt_in("live_e2e_readonly", env)
        with pytest.raises(h.LiveSkip):
            h.authorize_opt_in("live_e2e", env)
    assert h.authorize_opt_in("live_e2e_readonly", {h.OPT_IN_ENV: "1"}) == "1"
    assert h.authorize_opt_in("live_e2e", {h.OPT_IN_ENV: "1"}) == "1"


def test_opt_in_gate_never_reads_dotenv_or_credentials(monkeypatch):
    def _forbid(*args, **kwargs):
        raise AssertionError("credential access occurred before gate")

    monkeypatch.setattr(h, "read_dotenv", _forbid)
    monkeypatch.setattr(h, "load_live_credentials", _forbid)
    assert h.live_opt_in_enabled({h.OPT_IN_ENV: "1"}) is True
    assert h.live_opt_in_enabled({}) is False
    with pytest.raises(h.LiveCheckError):
        h.authorize_opt_in("other", {h.OPT_IN_ENV: "1"})


# --- T004/T005: credential boundary ----------------------------------------


def test_env_precedence_and_blank_override_has_no_fallback(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        f"API_TEST_TOKEN={TOKEN_A}\nAPI_E2E_TEST_SA_TOKEN={TOKEN_B}\n",
        encoding="utf-8",
    )
    env = {h.OPT_IN_ENV: "1", "API_TEST_TOKEN": TOKEN_A + "-override"}
    creds = h.load_live_credentials(h.TOKEN_KEYS, env=env, dotenv_path=dotenv)
    assert creds["API_TEST_TOKEN"].reveal() == TOKEN_A + "-override"
    assert creds["API_E2E_TEST_SA_TOKEN"].reveal() == TOKEN_B

    blank_env = {h.OPT_IN_ENV: "1", "API_TEST_TOKEN": "   "}
    creds = h.load_live_credentials(h.TOKEN_KEYS, env=blank_env, dotenv_path=dotenv)
    assert "API_TEST_TOKEN" not in creds
    assert creds["API_E2E_TEST_SA_TOKEN"].reveal() == TOKEN_B


def test_credential_loading_requires_gate_and_keeps_named_keys(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "OTHER_KEY=ignored\n"
        'API_TEST_TOKEN="$() not executed"\n'
        "API_E2E_TEST_SA_TOKEN=second-value\n",
        encoding="utf-8",
    )
    with pytest.raises(h.LiveSkip):
        h.load_live_credentials(("API_TEST_TOKEN",), env={}, dotenv_path=dotenv)
    creds = h.load_live_credentials(
        ("API_TEST_TOKEN",),
        env={h.OPT_IN_ENV: "1"},
        dotenv_path=dotenv,
    )
    assert set(creds) == {"API_TEST_TOKEN"}
    assert creds["API_TEST_TOKEN"].reveal() == "$() not executed"
    assert h.parse_dotenv_text("A=1\n# c\nB='two'\n", ["B"]) == {"B": "two"}


def test_secret_interface_never_formats_raw_value():
    secret = h.Secret(TOKEN_A)
    assert TOKEN_A not in repr(secret)
    assert TOKEN_A not in str(secret)
    assert TOKEN_A not in f"{secret!r}"
    with pytest.raises(ValueError):
        h.Secret("   ")


def test_missing_credential_skip_names_only_keys(tmp_path):
    with pytest.raises(h.LiveSkip) as excinfo:
        h.authorize_sandbox(
            env={h.OPT_IN_ENV: "1"},
            primary_api=FakeApi(),
            setup_api=FakeApi(
                user={"id": 2, "email": "sa@example.com", "username": "sa"}
            ),
            dotenv_path=_missing_dotenv(tmp_path),
        )
    message = str(excinfo.value)
    assert "API_TEST_TOKEN" in message
    assert TOKEN_A not in message and TOKEN_B not in message


# --- T006/T007: token leak scan -------------------------------------------


def test_leak_scan_fails_without_quoting_value():
    token = h.Secret(TOKEN_A)
    channels = {
        "stdout": h.PrivateText(f"prefix {TOKEN_A} suffix"),
        "stderr": h.PrivateText("clean"),
        "html": h.PrivateText(f"<p>{TOKEN_A}</p>"),
    }
    assert TOKEN_A not in repr(channels)
    with pytest.raises(h.LiveCheckError) as excinfo:
        h.assert_no_token_leaks(channels, [token, h.Secret(TOKEN_B)])
    message = str(excinfo.value)
    assert "stdout" in message and "html" in message
    assert TOKEN_A not in message
    assert "prefix" not in message and "<p>" not in message


def test_leak_scan_passes_when_tokens_are_absent():
    h.assert_no_token_leaks(
        {"stdout": "clean output", "stderr": "", "html": "<p>ok</p>"},
        [h.Secret(TOKEN_A), h.Secret(TOKEN_B)],
    )


def test_spec_notice_round_trip_matches_spec_source():
    notice = h.spec_notice()
    assert notice.startswith("Niniejszy raport ma charakter zestawienia")
    rendered = f'<h1>Title</h1>\n  <p lang="pl" class="report-notice">{notice}</p>'
    assert h.report_notice(rendered) == notice
    with pytest.raises(h.LiveCheckError):
        h.report_notice(f"<h1>Title</h1><details><p lang='pl'>{notice}</p></details>")
    with pytest.raises(h.LiveCheckError):
        h.report_notice("<h1>Title</h1><p>No notice</p>")


# --- T008: selection matrix (collect-only; no live case runs) --------------


def _run_pytest_subprocess(
    tmp_path: Path,
    extra: list[str],
    *,
    env_override: dict[str, str] | None = None,
    guard_io: bool = False,
) -> subprocess.CompletedProcess:
    site_dir = tmp_path / "site"
    site_dir.mkdir(exist_ok=True)
    if guard_io:
        (site_dir / "sitecustomize.py").write_text(
            "import builtins, io, socket\n"
            "_open = builtins.open\n"
            "def _guard_open(file, *args, **kwargs):\n"
            "    text = str(file)\n"
            "    if text == '.env' or text.endswith('/.env'):\n"
            "        raise AssertionError('unexpected dotenv read')\n"
            "    return _open(file, *args, **kwargs)\n"
            "builtins.open = _guard_open\n"
            "io.open = _guard_open\n"
            "_connect = socket.socket.connect\n"
            "def _guard_connect(self, address):\n"
            "    host = address[0] if isinstance(address, tuple) and address else ''\n"
            "    if host not in ('127.0.0.1', '::1', 'localhost'):\n"
            "        raise AssertionError('unexpected external connection')\n"
            "    return _connect(self, address)\n"
            "socket.socket.connect = _guard_connect\n",
            encoding="utf-8",
        )
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "PYTEST_ADDOPTS",
            h.OPT_IN_ENV,
            "API_TEST_TOKEN",
            "API_E2E_TEST_SA_TOKEN",
            h.SANDBOX_PROJECT_ENV,
            h.SANDBOX_PROJECT_ID_ENV,
            h.AUTHOR_EMAIL_ENV,
            h.READONLY_DATE_ENV,
        }
    }
    pythonpath = [str(SRC_DIR)]
    if guard_io:
        pythonpath.insert(0, str(site_dir))
    existing = os.environ.get("PYTHONPATH")
    if existing:
        pythonpath.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(pythonpath)
    if env_override:
        env.update(env_override)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "--collect-only",
        "-q",
        "-p",
        "no:cacheprovider",
        "--basetemp",
        str(tmp_path / "basetemp"),
        *extra,
    ]
    return subprocess.run(
        command,
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _collected_nodes(stdout: str) -> set[str]:
    nodes: set[str] = set()
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("tests/e2e/test_kuper_e2e.py::"):
            nodes.add(line)
    return nodes


def test_selection_matrix_has_no_live_overlap(tmp_path):
    env = _sandbox_env(tmp_path)
    env.update(
        {
            "PYTEST_ADDOPTS": "",
        }
    )
    env.pop("PYTEST_ADDOPTS")
    default = _run_pytest_subprocess(tmp_path, [], env_override=env)
    assert default.returncode == 0, default.stdout + default.stderr
    default_nodes = _collected_nodes(default.stdout)
    assert len(default_nodes) == 2
    assert "test_cli_accepts_end_date_in_real_subprocess" in default.stdout
    assert (
        "test_report_artifact_check_accepts_redesigned_layout_period_and_footer"
        in default.stdout
    )

    offline = _run_pytest_subprocess(
        tmp_path,
        [
            "-o",
            "addopts=",
            "-m",
            "not live_e2e and not live_e2e_readonly",
            "tests/e2e/test_kuper_e2e.py",
        ],
        env_override=env,
    )
    assert offline.returncode == 0, offline.stdout + offline.stderr
    assert _collected_nodes(offline.stdout) == default_nodes

    readonly = _run_pytest_subprocess(
        tmp_path,
        [
            "-o",
            "addopts=",
            "-m",
            "live_e2e_readonly",
            "tests/e2e/test_kuper_e2e.py",
        ],
        env_override=env,
        guard_io=True,
    )
    assert readonly.returncode == 0, readonly.stdout + readonly.stderr
    readonly_nodes = _collected_nodes(readonly.stdout)
    assert len(readonly_nodes) == 1
    assert readonly_nodes.isdisjoint(default_nodes)

    sandbox = _run_pytest_subprocess(
        tmp_path,
        ["-o", "addopts=", "-m", "live_e2e", "tests/e2e/test_kuper_e2e.py"],
        env_override=env,
        guard_io=True,
    )
    assert sandbox.returncode == 0, sandbox.stdout + sandbox.stderr
    sandbox_nodes = _collected_nodes(sandbox.stdout)
    assert len(sandbox_nodes) == 11
    assert sandbox_nodes.isdisjoint(default_nodes | readonly_nodes)
    assert len(default_nodes | readonly_nodes | sandbox_nodes) == 14


# --- T009/T010: opt-in guard skips before credentials, children, or sockets --


def test_live_markers_skip_without_opt_in_before_io(tmp_path):
    env = {
        "API_TEST_TOKEN": TOKEN_A,
        "API_E2E_TEST_SA_TOKEN": TOKEN_B,
        h.SANDBOX_PROJECT_ENV: h.SANDBOX_PATH,
        h.SANDBOX_PROJECT_ID_ENV: "77",
        "KUPER_RUN_LIVE_E2E": "0",
    }
    command_base = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-rs",
        "-p",
        "no:cacheprovider",
        "--basetemp",
        str(tmp_path / "basetemp"),
        "-o",
        "addopts=",
        "tests/e2e/test_kuper_e2e.py",
    ]
    site_dir = tmp_path / "site"
    site_dir.mkdir(exist_ok=True)
    (site_dir / "sitecustomize.py").write_text(
        "import builtins, io, socket\n"
        "_open = builtins.open\n"
        "def _guard_open(file, *args, **kwargs):\n"
        "    text = str(file)\n"
        "    if text == '.env' or text.endswith('/.env'):\n"
        "        raise AssertionError('unexpected dotenv read')\n"
        "    return _open(file, *args, **kwargs)\n"
        "builtins.open = _guard_open\n"
        "io.open = _guard_open\n"
        "_connect = socket.socket.connect\n"
        "def _guard_connect(self, address):\n"
        "    host = address[0] if isinstance(address, tuple) and address else ''\n"
        "    if host not in ('127.0.0.1', '::1', 'localhost'):\n"
        "        raise AssertionError('unexpected external connection')\n"
        "    return _connect(self, address)\n"
        "socket.socket.connect = _guard_connect\n",
        encoding="utf-8",
    )
    run_env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTEST_ADDOPTS", "KUPER_RUN_LIVE_E2E"}
    }
    run_env.update(env)
    run_env["PYTHONPATH"] = os.pathsep.join(
        [str(site_dir), str(SRC_DIR)]
        + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
    )
    for selector, expected in (("live_e2e_readonly", 1), ("live_e2e", 11)):
        result = subprocess.run(
            [*command_base[:-1], "-m", selector, command_base[-1]],
            cwd=str(REPO_ROOT),
            env=run_env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert f"{expected} skipped" in result.stdout
        assert "requires KUPER_RUN_LIVE_E2E=1 opt-in" in result.stdout
    # Selecting one live group must not collect the other.
    collect = _run_pytest_subprocess(
        tmp_path,
        ["-o", "addopts=", "-m", "live_e2e_readonly", "tests/e2e/test_kuper_e2e.py"],
        env_override={**env, "KUPER_RUN_LIVE_E2E": "1"},
        guard_io=True,
    )
    assert collect.returncode == 0
    assert len(_collected_nodes(collect.stdout)) == 1


# --- T011: loopback server and updated offline subprocess case -------------


def test_loopback_server_is_controlled_and_closes():
    calls: list[tuple[str, str]] = []

    def responder(method, path, headers, body):
        calls.append((method, path))
        return 200, {"Content-Type": "application/json"}, b'{"ok": true}'

    with h.LoopbackServer(responder) as server:
        response = requests.get(server.url + "/hello", timeout=5)
        assert response.json() == {"ok": True}
        url = server.url
    assert calls == [("GET", "/hello")]
    assert server.requests == [("GET", "/hello")]
    with pytest.raises(requests.RequestException):
        requests.get(url + "/after", timeout=2)


# --- T012/T013: Requests guard and child bootstrap -------------------------


def _install_loopback_guard(server_url: str):
    trace: dict = {}
    guard = h.install_requests_guard(h.GuardPolicy(server_url), trace)
    return guard, trace


def test_guard_allows_get_and_records_only_allowlisted_fields():
    with h.LoopbackServer() as server:
        guard, trace = _install_loopback_guard(server.url)
        try:
            response = requests.get(
                server.url + "/api/v4/projects/77/repository/commits",
                params={
                    "ref_name": "a" * 40 + ".." + "b" * 40,
                    "since": "secret-query-value",
                },
                headers={"PRIVATE-TOKEN": "header-secret-value"},
                timeout=5,
            )
            assert response.text == "ok"
        finally:
            guard.restore()
    assert trace["installed"] is True
    assert trace["violations"] == 0
    records = trace["requests"]
    assert records == [
        {
            "method": "GET",
            "endpoint_kind": "commits",
            "project_id": 77,
            "commit": None,
            "commit_range": "a" * 40 + ".." + "b" * 40,
        }
    ]
    serialized = json.dumps(trace)
    assert "secret-query-value" not in serialized
    assert "header-secret-value" not in serialized
    assert "PRIVATE-TOKEN" not in serialized


def test_guard_classifies_path_encoded_merge_request_detail_read():
    with h.LoopbackServer() as server:
        guard, trace = _install_loopback_guard(server.url)
        try:
            response = requests.get(
                server.url + "/api/v4/projects/group%2Fsub%2Fproject/merge_requests/42",
                headers={"PRIVATE-TOKEN": "header-secret-value"},
                timeout=5,
            )
            assert response.text == "ok"
        finally:
            guard.restore()
    assert trace["installed"] is True
    assert trace["violations"] == 0
    assert trace["requests"] == [
        {
            "method": "GET",
            "endpoint_kind": "merge_request_by_path",
            "project_id": None,
            "commit": None,
            "commit_range": None,
        }
    ]
    serialized = json.dumps(trace)
    assert "header-secret-value" not in serialized
    assert "PRIVATE-TOKEN" not in serialized


def test_guard_denies_non_get_before_send():
    with h.LoopbackServer() as server:
        guard, trace = _install_loopback_guard(server.url)
        try:
            with pytest.raises(h.GuardViolation):
                requests.post(server.url + "/api/v4/projects", timeout=5)
            with pytest.raises(h.GuardViolation):
                requests.put(server.url + "/api/v4/user", timeout=5)
        finally:
            guard.restore()
    assert server.requests == []
    assert trace["violations"] == 2
    assert trace["requests"] == []


def test_guard_denies_off_origin_and_userinfo_urls_before_send():
    with h.LoopbackServer() as allowed, h.LoopbackServer() as other:
        guard, trace = _install_loopback_guard(allowed.url)
        try:
            with pytest.raises(h.GuardViolation):
                requests.get(other.url + "/api/v4/user", timeout=5)
            with pytest.raises(h.GuardViolation):
                requests.get(
                    allowed.url.replace("http://", "http://user:pass@") + "/x",
                    timeout=5,
                )
            with pytest.raises(h.GuardViolation):
                requests.get("ftp://127.0.0.1/file", timeout=5)
        finally:
            guard.restore()
    assert other.requests == []
    assert allowed.requests == []
    assert trace["violations"] == 3


def test_guard_intercepts_off_origin_redirect_before_send():
    with h.LoopbackServer() as target:

        def redirect_responder(method, path, headers, body):
            return 302, {"Location": target.url + "/api/v4/user"}, b""

        with h.LoopbackServer(redirect_responder) as origin:
            guard, trace = _install_loopback_guard(origin.url)
            try:
                with pytest.raises(h.GuardViolation):
                    requests.get(origin.url + "/start", allow_redirects=True, timeout=5)
            finally:
                guard.restore()
    assert origin.requests == [("GET", "/start")]
    assert target.requests == []
    assert trace["violations"] == 1


def test_guard_install_failure_is_fail_closed():
    class FrozenMeta(type):
        def __setattr__(cls, name, value):
            raise TypeError("frozen session class")

    class FrozenSession(metaclass=FrozenMeta):
        @staticmethod
        def send(session, request, **kwargs):
            return None

    with pytest.raises(h.GuardInstallError):
        h.install_requests_guard(
            h.GuardPolicy("http://127.0.0.1:1"), {}, session_class=FrozenSession
        )


def test_child_bootstrap_fails_closed_before_cli_entry(tmp_path):
    called: list[str] = []
    trace_path = tmp_path / "trace.json"

    def failing_installer(policy, trace):
        raise h.GuardInstallError("install failed")

    def fake_cli():
        called.append("cli")
        return 0

    code = h.child_main(
        ["--instance", "https://gitlab.com"],
        trace_path=trace_path,
        allowed_origin="https://gitlab.com",
        cli_entry=fake_cli,
        installer=failing_installer,
    )
    assert code == h.GUARD_INSTALL_EXIT
    assert called == []
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    assert trace["installed"] is False
    assert trace["install_failure"] is True


def test_guarded_child_runs_cli_against_loopback(tmp_path):
    def responder(method, path, headers, body):
        base_path = path.split("?", 1)[0]
        if base_path == "/api/v4/user":
            return (
                200,
                {"Content-Type": "application/json"},
                json.dumps(
                    {"email": "dev@example.com", "username": "devuser", "id": 1}
                ).encode(),
            )
        if base_path == "/api/v4/events":
            return 200, {"Content-Type": "application/json"}, b"[]"
        return 404, {"Content-Type": "application/json"}, b"{}"

    token = h.Secret("dummy-loopback-token-9021")
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    with h.LoopbackServer(responder) as server:
        run_dir = tmp_path / "run"
        config_dir = tmp_path / "private"
        with h.private_config_file(config_dir, token) as config_path:
            result = h.run_guarded_kuper(
                [
                    "--instance",
                    server.url,
                    "--start-date",
                    today,
                    "--end-date",
                    today,
                    "--config",
                    str(config_path),
                ],
                allowed_origin=server.url,
                run_dir=run_dir,
                extra_env={"PYTHONPATH": str(SRC_DIR)},
                timeout_s=60,
            )
    assert result.installed is True
    assert result.violation is False
    assert result.requests
    assert result.requests[0].method == "GET"
    assert result.requests[0].endpoint_kind == "user"
    assert result.returncode == 0, result.stdout + result.stderr
    h.assert_no_token_leaks(result.text_channels(), [token, h.Secret(TOKEN_B)])
    assert all(record.method == "GET" for record in result.requests)


def test_guarded_child_records_trace_when_cli_fails(tmp_path):
    def responder(method, path, headers, body):
        return 500, {"Content-Type": "application/json"}, b"{}"

    token = h.Secret("dummy-loopback-token-remembered")
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    with h.LoopbackServer(responder) as server:
        run_dir = tmp_path / "run"
        with h.private_config_file(tmp_path / "private", token) as config_path:
            result = h.run_guarded_kuper(
                [
                    "--instance",
                    server.url,
                    "--start-date",
                    today,
                    "--end-date",
                    today,
                    "--config",
                    str(config_path),
                ],
                allowed_origin=server.url,
                run_dir=run_dir,
                extra_env={"PYTHONPATH": str(SRC_DIR)},
                timeout_s=60,
            )
    assert result.installed is True
    assert result.violation is False
    assert result.returncode != 0
    assert result.requests[0].endpoint_kind == "user"
    assert token.reveal() not in result.stdout + result.stderr


# --- T014/T015: read-only UTC window resolution ----------------------------


def test_read_only_window_defaults_to_previous_utc_day_once():
    calls: list[int] = []

    def clock():
        calls.append(1)
        return datetime.datetime(2026, 12, 24, 0, 0, 1, tzinfo=datetime.timezone.utc)

    window = h.resolve_read_only_window({}, clock=clock)
    assert calls == [1]
    assert window.start_label == "2026-12-23"
    assert window.end_label == "2026-12-23"


def test_read_only_window_accepts_explicit_supported_date():
    env = {h.READONLY_DATE_ENV: "2026-12-20"}
    now = datetime.datetime(2026, 12, 24, 12, 0, tzinfo=datetime.timezone.utc)
    window = h.resolve_read_only_window(env, clock=lambda: now)
    assert (window.start_label, window.end_label) == ("2026-12-20", "2026-12-20")
    limit_day = (now.date() - datetime.timedelta(days=32)).isoformat()
    window = h.resolve_read_only_window(
        {h.READONLY_DATE_ENV: limit_day}, clock=lambda: now
    )
    assert window.start_label == limit_day


@pytest.mark.parametrize(
    "value",
    ["", "2026-1-1", "2026-13-01", "2026-02-30", "2026/12/20", "2026-12-20 "],
)
def test_read_only_window_rejects_invalid_values(value):
    env = {h.READONLY_DATE_ENV: value}
    now = datetime.datetime(2026, 12, 24, 12, 0, tzinfo=datetime.timezone.utc)
    with pytest.raises(h.WindowError):
        h.resolve_read_only_window(env, clock=lambda: now)


def test_read_only_window_rejects_future_and_out_of_lookback():
    now = datetime.datetime(2026, 12, 24, 12, 0, tzinfo=datetime.timezone.utc)
    with pytest.raises(h.WindowError):
        h.resolve_read_only_window(
            {h.READONLY_DATE_ENV: "2026-12-25"}, clock=lambda: now
        )
    with pytest.raises(h.WindowError):
        h.resolve_read_only_window(
            {h.READONLY_DATE_ENV: "2026-11-21"}, clock=lambda: now
        )


def test_sandbox_window_ignores_read_only_date_and_uses_observed_events(
    monkeypatch,
):
    monkeypatch.setenv(h.READONLY_DATE_ENV, "not-a-date")
    now = datetime.datetime(2026, 12, 24, 23, 59, tzinfo=datetime.timezone.utc)
    window = h.window_from_observed_timestamps(
        [
            "2026-12-24T22:10:00Z",
            "2026-12-24T23:58:12+00:00",
        ],
        now=now,
    )
    assert (window.start_label, window.end_label) == ("2026-12-24", "2026-12-24")
    with pytest.raises(h.WindowError):
        h.window_from_observed_timestamps(["2026-12-24T10:00:00"], now=now)
    with pytest.raises(h.WindowError):
        h.window_from_observed_timestamps([], now=now)


# --- T018: read-only smoke acceptance regressions (offline) ----------------


def test_read_only_credentials_skip_before_network(tmp_path, monkeypatch):
    calls: list[str] = []

    def _forbid(*args, **kwargs):
        calls.append("network")
        raise AssertionError("network use before skip")

    monkeypatch.setattr(requests, "request", _forbid)
    with pytest.raises(h.LiveSkip):
        h.require_read_only_token(
            env={h.OPT_IN_ENV: "1"}, dotenv_path=_missing_dotenv(tmp_path)
        )
    with pytest.raises(h.LiveSkip):
        h.require_read_only_token(
            env={h.OPT_IN_ENV: "1", h.READONLY_TOKEN_KEY: "   "},
            dotenv_path=_missing_dotenv(tmp_path),
        )
    with pytest.raises(h.LiveSkip):
        h.require_read_only_token(env={}, dotenv_path=_missing_dotenv(tmp_path))
    assert calls == []
    token = h.require_read_only_token(
        env={h.OPT_IN_ENV: "1", h.READONLY_TOKEN_KEY: TOKEN_A},
        dotenv_path=_missing_dotenv(tmp_path),
    )
    assert token.reveal() == TOKEN_A


def test_guard_clean_fails_on_violation_even_with_exit_zero():
    good = h.GuardedRun(
        returncode=0,
        installed=True,
        violation=False,
        requests=(h.RequestRecord(method="GET", endpoint_kind="user"),),
    )
    h.assert_guard_clean(good)
    with pytest.raises(h.LiveCheckError):
        h.assert_guard_clean(
            h.GuardedRun(returncode=0, installed=False, violation=False)
        )
    with pytest.raises(h.LiveCheckError):
        h.assert_guard_clean(h.GuardedRun(returncode=0, installed=True, violation=True))
    with pytest.raises(h.LiveCheckError):
        h.assert_guard_clean(
            h.GuardedRun(
                returncode=0,
                installed=True,
                violation=False,
                requests=(
                    h.RequestRecord(method="POST", endpoint_kind="merge_requests"),
                ),
            )
        )


def test_incomplete_coverage_is_not_a_verified_smoke_result():
    incomplete = h.parse_terminal_summary(
        "Report period: 2026-12-23 to 2026-12-23 (UTC)\n"
        "Coverage status: incomplete\n"
        "GAP [activity] user: push activity unavailable - missing\n"
    )
    assert incomplete.coverage_status == "incomplete"
    with pytest.raises(h.LiveCheckError):
        h.assert_verified_complete(incomplete)
    missing = h.parse_terminal_summary("No summary here\n")
    with pytest.raises(h.LiveCheckError):
        h.assert_verified_complete(missing)
    complete = h.parse_terminal_summary(
        "Report period: 2026-12-23 to 2026-12-23 (UTC)\n"
        "Coverage status: complete\n"
        "Report generated: /tmp/commit_report_dev_1.html\n"
    )
    h.assert_verified_complete(complete)
    assert complete.report_path == "/tmp/commit_report_dev_1.html"


def test_leak_failure_does_not_quote_captured_output():
    channels = {
        "stdout": h.PrivateText("ok"),
        "stderr": h.PrivateText(f"token={TOKEN_A}"),
        "html": h.PrivateText("<p>ok</p>"),
    }
    assert TOKEN_A not in repr(channels)
    with pytest.raises(h.LiveCheckError) as excinfo:
        h.assert_no_token_leaks(channels, [h.Secret(TOKEN_A)])
    message = str(excinfo.value)
    assert "stderr" in message
    assert TOKEN_A not in message
    assert "token=" not in message


def test_private_config_is_0600_removed_after_use(tmp_path):
    token = h.Secret('quoted-"token"-#')
    config_dir = tmp_path / "private-config"
    with h.private_config_file(
        config_dir,
        token,
        excludes=[h.SANDBOX_PATH],
        aliases=["alias@example.com"],
    ) as path:
        assert path.exists()
        assert path.stat().st_mode & 0o777 == 0o600
        assert config_dir.stat().st_mode & 0o777 == 0o700
        assert token.reveal() not in path.name
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert loaded == {
            "token": 'quoted-"token"-#',
            "excludes": [h.SANDBOX_PATH],
            "author_emails": ["alias@example.com"],
        }
    assert not path.exists()
    with pytest.raises(RuntimeError):
        with h.private_config_file(tmp_path / "other", token):
            raise RuntimeError("boom")
    assert list((tmp_path / "other").glob("*")) == []


# --- T019/T020: sandbox authorization and identity preflight ---------------


def test_sandbox_preflight_accepts_approved_identity(tmp_path):
    env = _sandbox_env(tmp_path)
    primary = FakeApi(user={"id": 1, "email": "dev@example.com", "username": "dev"})
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    auth = h.authorize_sandbox(
        env=env,
        primary_api=primary,
        setup_api=setup,
        dotenv_path=_missing_dotenv(tmp_path),
    )
    assert auth.mode == "live_e2e"
    assert auth.opt_in == "1"
    assert auth.origin == h.GITLAB_ORIGIN
    assert auth.sandbox_path == h.SANDBOX_PATH
    assert auth.project_id == 77
    assert auth.window is None
    assert auth.alias_email == "alias@example.com"
    assert TOKEN_A not in repr(auth) and TOKEN_B not in repr(auth)
    assert isinstance(auth.primary_token, h.Secret)
    assert ("project_by_path", h.SANDBOX_PATH) in primary.calls
    assert ("project_by_id", 77) in primary.calls
    assert ("project_by_path", h.SANDBOX_PATH) in setup.calls
    assert ("user", None) in primary.calls and ("user", None) in setup.calls
    window = h.ReportingWindow(datetime.date(2026, 12, 23), datetime.date(2026, 12, 23))
    assert auth.with_window(window).window == window


@pytest.mark.parametrize(
    "overrides",
    [
        {h.SANDBOX_PROJECT_ENV: None},
        {h.SANDBOX_PROJECT_ENV: ""},
        {h.SANDBOX_PROJECT_ENV: "   "},
        {h.SANDBOX_PROJECT_ENV: "mrachuta-public/kuper-e2e "},
        {h.SANDBOX_PROJECT_ENV: "https://gitlab.com/mrachuta-public/kuper-e2e"},
        {h.SANDBOX_PROJECT_ENV: "mrachuta-public/kuper-e2e.git"},
        {h.SANDBOX_PROJECT_ENV: "mrachuta-public/kuper-e2e-lookalike"},
        {h.SANDBOX_PROJECT_ENV: "other/kuper-e2e"},
        {h.SANDBOX_PROJECT_ID_ENV: None},
        {h.SANDBOX_PROJECT_ID_ENV: ""},
        {h.SANDBOX_PROJECT_ID_ENV: "0"},
        {h.SANDBOX_PROJECT_ID_ENV: "01"},
        {h.SANDBOX_PROJECT_ID_ENV: "-5"},
        {h.SANDBOX_PROJECT_ID_ENV: "+5"},
        {h.SANDBOX_PROJECT_ID_ENV: "5 "},
        {h.SANDBOX_PROJECT_ID_ENV: "abc"},
        {h.SANDBOX_PROJECT_ID_ENV: "123abc"},
    ],
)
def test_sandbox_preflight_rejects_unsafe_targets_before_lookup(tmp_path, overrides):
    env = _sandbox_env(tmp_path, **overrides)
    primary = FakeApi()
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    with pytest.raises(h.AuthorizationError) as excinfo:
        h.authorize_sandbox(
            env=env,
            primary_api=primary,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    message = str(excinfo.value)
    assert TOKEN_A not in message and TOKEN_B not in message
    assert primary.calls == [] and setup.calls == []


def test_sandbox_preflight_rejects_unapproved_origin(tmp_path):
    env = _sandbox_env(tmp_path)
    for origin in (
        "http://gitlab.com",
        "https://gitlab.example",
        "https://gitlab.com:8443",
    ):
        api = FakeApi(origin=origin)
        with pytest.raises(h.AuthorizationError):
            h.authorize_sandbox(
                env=env,
                primary_api=api,
                setup_api=FakeApi(
                    user={"id": 2, "email": "sa@example.com", "username": "sa"}
                ),
                dotenv_path=_missing_dotenv(tmp_path),
            )


@pytest.mark.parametrize(
    "by_path,by_id",
    [
        (
            {"id": 78, "path_with_namespace": h.SANDBOX_PATH},
            {"id": 78, "path_with_namespace": h.SANDBOX_PATH},
        ),
        (
            {"id": 77, "path_with_namespace": h.SANDBOX_PATH + "-lookalike"},
            {"id": 77, "path_with_namespace": h.SANDBOX_PATH},
        ),
        (
            {"id": 77, "path_with_namespace": h.SANDBOX_PATH},
            {"id": 77, "path_with_namespace": "mrachuta-public/other"},
        ),
        (
            {"id": 77, "path_with_namespace": h.SANDBOX_PATH},
            {"id": "77", "path_with_namespace": h.SANDBOX_PATH},
        ),
        ({"id": 77}, {"id": 77, "path_with_namespace": h.SANDBOX_PATH}),
    ],
)
def test_sandbox_preflight_requires_matching_exact_lookups(tmp_path, by_path, by_id):
    env = _sandbox_env(tmp_path)
    primary = FakeApi(by_path=by_path, by_id=by_id)
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    with pytest.raises(h.AuthorizationError):
        h.authorize_sandbox(
            env=env,
            primary_api=primary,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )


def test_sandbox_preflight_identity_errors_are_safe(tmp_path):
    env = _sandbox_env(tmp_path)
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    failing = FakeApi(error=h.GitLabRequestError("GET project failed with status 500"))
    with pytest.raises(h.AuthorizationError) as excinfo:
        h.authorize_sandbox(
            env=env,
            primary_api=failing,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    assert "GET project failed" not in str(excinfo.value)
    assert TOKEN_A not in str(excinfo.value)

    same_actor = FakeApi(user={"id": 1, "email": "dev@example.com", "username": "dev"})
    with pytest.raises(h.AuthorizationError):
        h.authorize_sandbox(
            env=env,
            primary_api=same_actor,
            setup_api=FakeApi(
                user={"id": 1, "email": "sa@example.com", "username": "sa"}
            ),
            dotenv_path=_missing_dotenv(tmp_path),
        )
    bad_profile = FakeApi(user={"id": 1, "email": "", "username": "dev"})
    with pytest.raises(h.AuthorizationError):
        h.authorize_sandbox(
            env=env,
            primary_api=bad_profile,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )


def test_sandbox_preflight_alias_rules(tmp_path):
    env = _sandbox_env(tmp_path, **{h.AUTHOR_EMAIL_ENV: "dev@example.com"})
    primary = FakeApi(user={"id": 1, "email": "dev@example.com", "username": "dev"})
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    with pytest.raises(h.AuthorizationError):
        h.authorize_sandbox(
            env=env,
            primary_api=primary,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    missing_alias = _sandbox_env(tmp_path, **{h.AUTHOR_EMAIL_ENV: None})
    with pytest.raises(h.LiveSkip):
        h.authorize_sandbox(
            env=missing_alias,
            primary_api=primary,
            setup_api=setup,
            require_alias=True,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    auth = h.authorize_sandbox(
        env=missing_alias,
        primary_api=primary,
        setup_api=setup,
        dotenv_path=_missing_dotenv(tmp_path),
    )
    assert auth.alias_email is None


def test_gitlab_rest_rejects_redirect_and_sanitizes_errors():
    token = h.Secret(TOKEN_A)
    calls: list[dict] = []

    def redirect_sender(**kwargs):
        calls.append(kwargs)
        return RestResponse(302, url="https://gitlab.com/api/v4/projects/77")

    rest = h.GitLabRest(token, sender=redirect_sender, pacer=_NoPacing())
    with pytest.raises(h.AuthorizationError) as excinfo:
        rest.get_project_by_path(h.SANDBOX_PATH)
    assert "redirect" in str(excinfo.value).lower()
    assert TOKEN_A not in str(excinfo.value)
    assert calls[0]["url"] == (
        "https://gitlab.com/api/v4/projects/mrachuta-public%2Fkuper-e2e"
    )
    assert token.reveal() not in calls[0]["url"]
    assert calls[0]["headers"] == {"PRIVATE-TOKEN": TOKEN_A}

    bad_origin = h.GitLabRest(
        token,
        sender=lambda **kwargs: RestResponse(
            200, {"id": 77}, url="https://evil.example/api/v4/projects/77"
        ),
        pacer=_NoPacing(),
    )
    with pytest.raises(h.AuthorizationError) as excinfo:
        bad_origin.get_project_by_path(h.SANDBOX_PATH)
    assert TOKEN_A not in str(excinfo.value)

    failing = h.GitLabRest(
        token,
        sender=lambda **kwargs: RestResponse(500, {"message": "secret-body"}),
        pacer=_NoPacing(),
    )
    with pytest.raises(h.GitLabRequestError) as excinfo:
        failing.get_user()
    message = str(excinfo.value)
    assert "secret-body" not in message and TOKEN_A not in message
    assert "status 500" in message

    invalid_json = h.GitLabRest(
        token,
        sender=lambda **kwargs: RestResponse(
            200, url="https://gitlab.com/api/v4/user", json_error=True
        ),
        pacer=_NoPacing(),
    )
    with pytest.raises(h.GitLabRequestError):
        invalid_json.get_user()


# --- T021/T022: constrained SSH Git wrapper --------------------------------


def test_git_env_isolates_inherited_config_and_removes_secrets():
    base = {
        "PATH": "/usr/bin",
        "HOME": "/tmp/home",
        "API_TEST_TOKEN": TOKEN_A,
        "API_E2E_TEST_SA_TOKEN": TOKEN_B,
        "HTTP_PROXY": "http://proxy.invalid",
        "https_proxy": "http://proxy.invalid",
        "GIT_CONFIG_GLOBAL": "/tmp/global.gitconfig",
        "GIT_ASKPASS": "askpass-script",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "url.rewrite.insteadOf",
        "GIT_SSH_COMMAND": "ssh -o StrictHostKeyChecking=no",
    }
    env = h.build_git_env("kuper-e2e-primary", base_env=base)
    assert env["PATH"] == "/usr/bin"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert "HostName=gitlab.com" in env["GIT_SSH_COMMAND"]
    assert "StrictHostKeyChecking=yes" in env["GIT_SSH_COMMAND"]
    assert "HostKeyAlias=gitlab.com" in env["GIT_SSH_COMMAND"]
    assert "UpdateHostKeys=no" in env["GIT_SSH_COMMAND"]
    assert "BatchMode=yes" in env["GIT_SSH_COMMAND"]
    assert "StrictHostKeyChecking=no" not in env["GIT_SSH_COMMAND"]
    for forbidden in (
        "API_TEST_TOKEN",
        "API_E2E_TEST_SA_TOKEN",
        "HTTP_PROXY",
        "https_proxy",
        "GIT_CONFIG_GLOBAL_INHERITED",
        "GIT_ASKPASS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_SSH_COMMAND_OLD",
    ):
        assert forbidden not in env
    assert TOKEN_A not in json.dumps(env)
    assert "url.rewrite" not in json.dumps(env)


def test_ssh_alias_and_remote_url_are_exact():
    for alias in ("gitlab.com", "kuper-e2e-primary2", "root"):
        with pytest.raises(h.AuthorizationError):
            h.sandbox_remote_url(alias)
    assert h.sandbox_remote_url("kuper-e2e-primary") == (
        "git@kuper-e2e-primary:mrachuta-public/kuper-e2e.git"
    )
    assert h.validate_remote_url(
        "kuper-e2e-setup", "git@kuper-e2e-setup:mrachuta-public/kuper-e2e.git"
    )
    for bad in (
        "https://oauth2:token@gitlab.com/mrachuta-public/kuper-e2e.git",
        "git@kuper-e2e-primary:mrachuta-public/kuper-e2e-lookalike.git",
        "git@gitlab.com:mrachuta-public/kuper-e2e.git",
        "ssh://git@kuper-e2e-primary/mrachuta-public/kuper-e2e.git",
    ):
        with pytest.raises(h.AuthorizationError):
            h.validate_remote_url("kuper-e2e-primary", bad)


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["push", "origin"],
        ["push", "upstream", "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a"],
        [
            "push",
            "--force",
            "origin",
            "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a",
        ],
        [
            "push",
            "-f",
            "origin",
            "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a",
        ],
        ["push", "origin", "+refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a"],
        [
            "push",
            "--force-with-lease",
            "origin",
            "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a",
        ],
        ["push", "origin", "refs/heads/kuper-e2e/run1/a:refs/heads/main"],
        ["push", "origin", "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run2/a"],
        ["push", "origin", "refs/heads/main:refs/heads/kuper-e2e/run1/a"],
        ["push", "origin", "refs/heads/kuper-e2e/run1/*:refs/heads/kuper-e2e/run1/*"],
        ["push", "--mirror", "origin"],
        ["push", "--all", "origin"],
        ["push", "--tags", "origin"],
        ["push", "--prune", "origin", "refs/heads/kuper-e2e/run1/a"],
        [
            "push",
            "--upload-pack=evil",
            "origin",
            "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a",
        ],
        ["push", "origin", "https://oauth2:token@gitlab.com/x.git"],
        ["push", "origin", "git@kuper-e2e-primary:mrachuta-public/kuper-e2e.git"],
        ["fetch", "--all"],
        ["fetch", "origin", "refs/heads/*:refs/kuper-e2e/run1/a"],
        ["fetch", "origin", "refs/heads/main:refs/kuper-e2e/run1/a"],
        ["fetch", "origin", "main"],
        ["fetch", "origin", "kuper-e2e/run1/a"],
        ["fetch", "origin", "refs/heads/kuper-e2e/run1/a:refs/heads/main"],
        ["commit", "--force", "-m", "msg"],
    ],
)
def test_invalid_git_arguments_are_rejected_before_execution(args):
    with pytest.raises(h.AuthorizationError):
        h.validate_git_args(args, run_id="run1")


def test_valid_git_arguments_are_accepted():
    assert h.validate_git_args(
        ["push", "origin", "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a"],
        run_id="run1",
    )
    assert h.validate_git_args(
        ["push", "origin", ":refs/heads/kuper-e2e/run1/a"], run_id="run1"
    )
    assert h.validate_git_args(
        ["fetch", "origin", "refs/heads/kuper-e2e/run1/a:refs/kuper-e2e/run1/a"],
        run_id="run1",
    )
    assert h.validate_git_args(["init"], run_id="run1")
    assert h.validate_git_args(["add", "-A"], run_id="run1")
    assert h.validate_git_args(["commit", "-m", "message"], run_id="run1")


def test_run_git_ssh_uses_isolated_local_commands_and_rejects_remote_mismatch(
    tmp_path,
):
    repo = tmp_path / "repo"
    repo.mkdir()
    h.run_git_ssh(repo, "run1", "kuper-e2e-primary", ["init"])
    h.configure_sandbox_remote(repo, "kuper-e2e-primary")
    assert (
        subprocess.run(
            ["git", "-C", str(repo), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        == "git@kuper-e2e-primary:mrachuta-public/kuper-e2e.git"
    )
    h.run_git_ssh(repo, "run1", "kuper-e2e-primary", ["config", "user.name", "Dev"])
    h.run_git_ssh(
        repo,
        "run1",
        "kuper-e2e-primary",
        ["config", "user.email", "dev@example.com"],
    )
    (repo / "file.txt").write_text("content\n", encoding="utf-8")
    h.run_git_ssh(repo, "run1", "kuper-e2e-primary", ["add", "-A"])
    h.run_git_ssh(
        repo,
        "run1",
        "kuper-e2e-primary",
        ["commit", "-m", "commit message"],
        extra_env={
            "GIT_AUTHOR_DATE": "2026-12-20T10:00:00+00:00",
            "GIT_COMMITTER_DATE": "2026-12-20T10:00:00+00:00",
        },
    )
    log = subprocess.run(
        ["git", "-C", str(repo), "log", "--format=%s"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "commit message" in log.stdout
    with pytest.raises(h.AuthorizationError):
        h.run_git_ssh(
            repo,
            "run1",
            "kuper-e2e-setup",
            [
                "push",
                "origin",
                "refs/heads/kuper-e2e/run1/a:refs/heads/kuper-e2e/run1/a",
            ],
        )
    with pytest.raises(h.AuthorizationError):
        h.run_git_ssh(
            repo,
            "run1",
            "kuper-e2e-primary",
            ["commit", "-m", "x"],
            extra_env={"API_TEST_TOKEN": TOKEN_A},
        )


# --- T023/T024: intent/ownership ledger and per-case context ---------------


def test_ledger_requires_complete_intent_fields_and_single_submission():
    ledger = _ledger()
    ref = "refs/heads/kuper-e2e/run1/case1-a"
    with pytest.raises(h.LedgerError):
        ledger.record_intent(
            "create_ref", ref=ref, expected_prior="a" * 40, expected_result="b" * 40
        )
    with pytest.raises(h.LedgerError):
        ledger.record_intent("create_ref", ref=ref)
    with pytest.raises((h.LedgerError, h.AuthorizationError)):
        ledger.record_intent(
            "create_ref", ref="refs/heads/main", expected_result="b" * 40
        )
    with pytest.raises((h.LedgerError, h.AuthorizationError)):
        ledger.record_intent(
            "create_ref", ref="refs/heads/kuper-e2e/run2/a", expected_result="b" * 40
        )
    with pytest.raises(h.LedgerError):
        ledger.record_intent("unknown_op", ref=ref)
    with pytest.raises(h.LedgerError):
        ledger.record_intent(
            "update_ref", ref=ref, expected_prior=None, expected_result="b" * 40
        )
    with pytest.raises(h.LedgerError):
        ledger.record_intent(
            "update_ref", ref=ref, expected_prior="notasha", expected_result="b" * 40
        )
    with pytest.raises((h.LedgerError, h.AuthorizationError)):
        ledger.record_intent(
            "create_mr", source_branch="x", target_branch="y", marker="m"
        )
    with pytest.raises(h.LedgerError):
        ledger.record_intent(
            "merge_mr",
            source_branch="kuper-e2e/run1/a",
            target_branch="kuper-e2e/run1/b",
            mr_iid=0,
        )
    intent = ledger.record_intent(
        "create_ref", ref=ref, expected_result="b" * 40, marker="marker-1"
    )
    ledger.mark_submitted(intent)
    with pytest.raises(h.LedgerError):
        ledger.mark_submitted(intent)
    with pytest.raises(h.LedgerError):
        ledger.mark_submitted(
            h.SandboxIntent(
                intent_id="other",
                run_id="run1",
                case_id="case1",
                operation="create_ref",
                project_id=77,
                ref=ref,
            )
        )
    ledger.set_outcome(intent, "confirmed")
    with pytest.raises(h.LedgerError):
        ledger.set_outcome(intent, "bogus")
    ledger.cleanup_started = True
    with pytest.raises(h.LedgerError):
        ledger.record_intent("create_ref", ref=ref, expected_result="b" * 40)


def test_ledger_claims_require_evidence_not_prefix_alone():
    ledger = _ledger()
    ref = "refs/heads/kuper-e2e/run1/case1-a"
    intent = ledger.record_intent("create_ref", ref=ref, expected_result="a" * 40)
    ledger.mark_submitted(intent)
    with pytest.raises(h.LedgerError):
        ledger.claim_branch(
            ref, intent_id=intent.intent_id, ownership_evidence="   ", head="a" * 40
        )
    with pytest.raises(h.LedgerError):
        ledger.claim_branch(
            "refs/heads/kuper-e2e/run1/case1-b",
            intent_id=intent.intent_id,
            ownership_evidence="evidence",
        )
    with pytest.raises(h.LedgerError):
        ledger.claim_branch(ref, intent_id="missing", ownership_evidence="evidence")
    protected = h.SandboxLedger(
        run_id="run1",
        case_id="case1",
        project_id=77,
        protected_refs=[ref],
        preexisting_refs=["refs/heads/kuper-e2e/run1/old"],
    )
    with pytest.raises(h.AuthorizationError):
        protected.record_intent("create_ref", ref=ref, expected_result="a" * 40)
    with pytest.raises(h.AuthorizationError):
        protected.claim_branch(ref, intent_id="x", ownership_evidence="evidence")
    unverified = ledger.record_unverified("branch", "refs/heads/main")
    assert unverified.owned is False
    resource = ledger.claim_branch(
        ref,
        intent_id=intent.intent_id,
        ownership_evidence="observed exact head after create",
        head="a" * 40,
        marker="marker-1",
    )
    assert resource.owned is True
    assert set(ledger.resources) == {("branch", ref), ("branch", "refs/heads/main")}


def test_case_context_enters_finally_before_first_mutating_intent():
    backend = FakeBackend()
    ref = "refs/heads/kuper-e2e/run1/case1-branch"
    with pytest.raises(RuntimeError):
        with h.SandboxCase(
            "case1", run_id="run1", project_id=77, backend=backend
        ) as case:
            intent = case.ledger.record_intent(
                "create_ref", ref=ref, expected_result="a" * 40
            )
            case.ledger.mark_submitted(intent)
            case.ledger.set_outcome(intent, "confirmed")
            case.ledger.claim_branch(
                ref,
                intent_id=intent.intent_id,
                ownership_evidence="created before failure",
                head="a" * 40,
            )
            backend.refs[ref] = "a" * 40
            raise RuntimeError("setup failure")
    assert ("delete_ref", ref) in backend.calls
    assert ref not in backend.refs
    assert case.ledger.cleanup_started is True
    assert case.cleanup_report is not None and case.cleanup_report.ok


def test_case_context_no_intents_does_no_writes_on_failure():
    backend = FakeBackend()
    with pytest.raises(ValueError):
        with h.SandboxCase("case1", run_id="run1", project_id=77, backend=backend):
            raise ValueError("before writes")
    assert backend.calls == []


# --- T025/T026: single submission, reconciliation, bounded polling ---------


def test_submit_once_ignores_ack_and_confirms_once():
    ledger = _ledger()
    ref = "refs/heads/kuper-e2e/run1/case1-a"
    intent = ledger.record_intent("create_ref", ref=ref, expected_result="a" * 40)
    submissions: list[int] = []
    confirmations: list[int] = []
    clock = FakeClock()

    def submit():
        submissions.append(1)
        return {"ack": "ignored"}

    def confirm():
        confirmations.append(1)
        return "confirmed"

    result = h.submit_once(
        ledger,
        intent,
        submit,
        confirm,
        clock=clock.monotonic,
        sleep=clock.sleep,
        timeout_s=5.0,
        poll_interval_s=1.0,
    )
    assert result is intent
    assert submissions == [1]
    assert confirmations == [1]
    assert intent.submitted is True
    assert intent.outcome == "confirmed"


def test_submit_once_lost_ack_reconciles_without_replay():
    ledger = _ledger()
    ref = "refs/heads/kuper-e2e/run1/case1-a"
    intent = ledger.record_intent("create_ref", ref=ref, expected_result="a" * 40)
    submissions: list[int] = []
    states = ["unknown", "confirmed"]
    clock = FakeClock()

    def submit():
        submissions.append(1)
        raise TimeoutError("acknowledgment lost")

    def confirm():
        return states.pop(0) if states else "confirmed"

    h.submit_once(
        ledger,
        intent,
        submit,
        confirm,
        clock=clock.monotonic,
        sleep=clock.sleep,
        timeout_s=5.0,
        poll_interval_s=0.5,
    )
    assert submissions == [1]
    assert intent.outcome == "confirmed"


def test_submit_once_unknown_outcome_fails_safely_and_cannot_replay():
    ledger = _ledger()
    ref = "refs/heads/kuper-e2e/run1/case1-a"
    intent = ledger.record_intent("create_ref", ref=ref, expected_result="a" * 40)
    submissions: list[int] = []
    confirms: list[int] = []
    clock = FakeClock()

    def submit():
        submissions.append(1)
        raise TimeoutError("disconnected")

    def confirm():
        confirms.append(1)
        return "unknown"

    with pytest.raises(h.UncertainWriteError) as excinfo:
        h.submit_once(
            ledger,
            intent,
            submit,
            confirm,
            clock=clock.monotonic,
            sleep=clock.sleep,
            timeout_s=1.0,
            poll_interval_s=0.25,
        )
    message = str(excinfo.value)
    assert "project 77" in message and "run1" in message and ref in message
    assert TOKEN_A not in message
    assert submissions == [1]
    assert 1 <= len(confirms) <= 6
    assert intent.outcome == "unknown"
    with pytest.raises(h.LedgerError):
        h.submit_once(
            ledger,
            intent,
            submit,
            confirm,
            clock=clock.monotonic,
            sleep=clock.sleep,
            timeout_s=1.0,
        )
    assert submissions == [1]


def test_submit_once_unavailable_reconciliation_fails_without_replay():
    ledger = _ledger()
    ref = "refs/heads/kuper-e2e/run1/case1-a"
    intent = ledger.record_intent("create_ref", ref=ref, expected_result="a" * 40)
    submissions: list[int] = []
    clock = FakeClock()

    def submit():
        submissions.append(1)

    def confirm():
        raise RuntimeError("reconciliation unavailable")

    with pytest.raises(h.UncertainWriteError):
        h.submit_once(
            ledger,
            intent,
            submit,
            confirm,
            clock=clock.monotonic,
            sleep=clock.sleep,
            timeout_s=0.5,
            poll_interval_s=0.25,
        )
    assert submissions == [1]


def test_fresh_run_uses_new_namespace_and_does_not_adopt_prior_resources():
    backend = FakeBackend()
    old_ref = "refs/heads/kuper-e2e/run1/case1-a"
    backend.refs[old_ref] = "a" * 40
    old_ledger = _ledger("run1")
    old_intent = old_ledger.record_intent(
        "create_ref", ref=old_ref, expected_result="a" * 40, marker="marker-old"
    )
    old_ledger.mark_submitted(old_intent)
    old_ledger.set_outcome(old_intent, "unknown")
    backend.reconcile[old_intent.intent_id] = h.ReconcileResult(outcome="unknown")
    new_ledger = _ledger("run2")
    new_intent = new_ledger.record_intent(
        "create_ref",
        ref="refs/heads/kuper-e2e/run2/case1-a",
        expected_result="b" * 40,
        marker="marker-new",
    )
    new_ledger.mark_submitted(new_intent)
    new_ledger.set_outcome(new_intent, "confirmed")
    new_ledger.claim_branch(
        "refs/heads/kuper-e2e/run2/case1-a",
        intent_id=new_intent.intent_id,
        ownership_evidence="fresh run created its own ref",
        head="b" * 40,
    )
    backend.refs["refs/heads/kuper-e2e/run2/case1-a"] = "b" * 40
    report = h.cleanup_resources(new_ledger, backend)
    assert report.ok
    assert old_ref in backend.refs
    assert "refs/heads/kuper-e2e/run2/case1-a" not in backend.refs
    assert old_intent.intent_id != new_intent.intent_id
    assert old_ledger.case_id == new_ledger.case_id


# --- T027/T028: finally cleanup and sanitized reporting --------------------


def test_cleanup_closes_mrs_before_deleting_refs_and_verifies():
    backend = FakeBackend()
    ledger = _ledger()
    source = "kuper-e2e/run1/case1-source"
    target = "kuper-e2e/run1/case1-target"
    source_ref = "refs/heads/" + source
    target_ref = "refs/heads/" + target
    backend.mrs[12] = {"state": "opened", "marker": "marker-1"}
    backend.refs[source_ref] = "a" * 40
    backend.refs[target_ref] = "b" * 40
    _own_mr(ledger, 12, source=source, target=target)
    _own_branch(ledger, source_ref)
    _own_branch(ledger, target_ref)
    report = h.cleanup_resources(ledger, backend)
    assert report.ok, report.unresolved
    assert backend.mrs[12]["state"] == "closed"
    assert source_ref not in backend.refs and target_ref not in backend.refs
    names = [call[0] for call in backend.calls]
    assert names.index("close_merge_request") < names.index("delete_ref")
    assert names.count("get_merge_request") == 2
    assert names.count("ref_exists") >= 4


def test_cleanup_accepts_already_terminal_mrs_and_absent_branches():
    backend = FakeBackend()
    ledger = _ledger()
    source = "kuper-e2e/run1/case1-source"
    target = "kuper-e2e/run1/case1-target"
    backend.mrs[12] = {"state": "merged"}
    backend.mrs[13] = {"state": "closed"}
    _own_mr(ledger, 12, source=source, target=target)
    _own_mr(
        ledger,
        13,
        source="kuper-e2e/run1/case1-source2",
        target="kuper-e2e/run1/case1-target2",
    )
    _own_branch(ledger, "refs/heads/kuper-e2e/run1/case1-gone")
    report = h.cleanup_resources(ledger, backend)
    assert report.ok
    writes = [
        call
        for call in backend.calls
        if call[0] in {"close_merge_request", "delete_ref"}
    ]
    assert len(writes) == 0


def test_cleanup_continues_after_failed_step_and_reports_unresolved():
    backend = FakeBackend()
    ledger = _ledger()
    first_ref = "refs/heads/kuper-e2e/run1/case1-first"
    second_ref = "refs/heads/kuper-e2e/run1/case1-second"
    backend.refs[first_ref] = "a" * 40
    backend.refs[second_ref] = "b" * 40
    _own_branch(ledger, first_ref)
    _own_branch(ledger, second_ref)
    backend.fail_next("delete_ref", RuntimeError("lost reply"))
    report = h.cleanup_resources(ledger, backend)
    assert not report.ok
    assert any(first_ref in item for item in report.unresolved)
    assert second_ref not in backend.refs
    assert first_ref in backend.refs
    assert any(second_ref in item for item in report.actions)


def test_cleanup_reconciles_failed_close_acknowledgment_with_fresh_read():
    class ClosingThenRaising(FakeBackend):
        def close_merge_request(self, iid: int) -> None:
            self.calls.append(("close_merge_request", iid))
            if iid in self.mrs:
                self.mrs[iid]["state"] = "closed"
            raise TimeoutError("lost close acknowledgment")

    backend = ClosingThenRaising()
    ledger = _ledger()
    backend.mrs[12] = {"state": "opened"}
    _own_mr(
        ledger,
        12,
        source="kuper-e2e/run1/case1-source",
        target="kuper-e2e/run1/case1-target",
    )
    report = h.cleanup_resources(ledger, backend)
    assert report.ok, report.unresolved
    assert backend.mrs[12]["state"] == "closed"
    assert any("MR !12" in action for action in report.actions)


def test_cleanup_reports_pending_reconciliation_confirmed_and_unknown():
    backend = FakeBackend()
    ledger = _ledger()
    confirmed_ref = "refs/heads/kuper-e2e/run1/case1-confirmed"
    unknown_ref = "refs/heads/kuper-e2e/run1/case1-unknown"
    backend.refs[confirmed_ref] = "a" * 40
    backend.refs[unknown_ref] = "b" * 40
    confirmed_intent = ledger.record_intent(
        "create_ref", ref=confirmed_ref, expected_result="a" * 40
    )
    ledger.mark_submitted(confirmed_intent)
    unknown_intent = ledger.record_intent(
        "create_ref", ref=unknown_ref, expected_result="b" * 40
    )
    ledger.mark_submitted(unknown_intent)
    backend.reconcile[confirmed_intent.intent_id] = h.ReconcileResult(
        outcome="confirmed", head="a" * 40
    )
    backend.reconcile[unknown_intent.intent_id] = h.ReconcileResult(outcome="unknown")
    report = h.cleanup_resources(ledger, backend)
    assert not report.ok
    assert confirmed_ref not in backend.refs
    assert unknown_ref in backend.refs
    assert any(confirmed_ref in action for action in report.actions)
    assert any(unknown_ref in item for item in report.unresolved)
    assert any("create_ref" in item for item in report.unresolved)


def test_cleanup_reconciles_confirmed_mr_and_closes_it():
    backend = FakeBackend()
    ledger = _ledger()
    source = "kuper-e2e/run1/case1-mr-source"
    target = "kuper-e2e/run1/case1-mr-target"
    backend.mrs[21] = {"state": "opened"}
    intent = ledger.record_intent(
        "create_mr", source_branch=source, target_branch=target, marker="marker-mr"
    )
    ledger.mark_submitted(intent)
    backend.reconcile[intent.intent_id] = h.ReconcileResult(
        outcome="confirmed",
        mr={
            "iid": 21,
            "marker": "marker-mr",
            "source_branch": source,
            "target_branch": target,
            "state": "opened",
        },
    )
    report = h.cleanup_resources(ledger, backend)
    assert report.ok, report.unresolved
    assert backend.mrs[21]["state"] == "closed"
    assert ("mr", "!21") in ledger.resources


def test_cleanup_rejects_unknown_ownership_and_leaves_unrelated_resource():
    backend = FakeBackend()
    ledger = _ledger()
    unverified_ref = "refs/heads/kuper-e2e/run1/case1-unverified"
    unrelated_ref = "refs/heads/kuper-e2e/other/case1-unrelated"
    backend.refs[unverified_ref] = "a" * 40
    backend.refs[unrelated_ref] = "b" * 40
    ledger.record_unverified("branch", unverified_ref)
    report = h.cleanup_resources(ledger, backend)
    assert not report.ok
    assert any("ownership unverified" in item for item in report.unresolved)
    assert unverified_ref in backend.refs
    assert unrelated_ref in backend.refs
    assert ("delete_ref", unverified_ref) not in backend.calls
    assert ("delete_ref", unrelated_ref) not in backend.calls


def test_cleanup_failure_preserves_original_failure_and_safe_identifiers():
    backend = FakeBackend()
    ref = "refs/heads/kuper-e2e/run1/case1-stuck"
    backend.refs[ref] = "a" * 40
    backend.fail_next("delete_ref", RuntimeError("failed"))
    original = ValueError("body assertion failed")
    with pytest.raises(h.CleanupFailureError) as excinfo:
        with h.SandboxCase(
            "case1", run_id="run1", project_id=77, backend=backend
        ) as case:
            intent = case.ledger.record_intent(
                "create_ref", ref=ref, expected_result="a" * 40
            )
            case.ledger.mark_submitted(intent)
            case.ledger.set_outcome(intent, "confirmed")
            case.ledger.claim_branch(
                ref,
                intent_id=intent.intent_id,
                ownership_evidence="created by this case",
                head="a" * 40,
            )
            raise original
    error = excinfo.value
    assert isinstance(error.__cause__, ValueError)
    assert error.__cause__ is original
    message = str(error)
    assert "project 77" in message and ref in message
    assert "failed" not in message
    assert TOKEN_A not in message and TOKEN_B not in message


def test_cleanup_pending_intent_reconcile_unavailable_is_unresolved():
    backend = FakeBackend()
    ledger = _ledger()
    ref = "refs/heads/kuper-e2e/run1/case1-pending"
    backend.refs[ref] = "a" * 40
    intent = ledger.record_intent("create_ref", ref=ref, expected_result="a" * 40)
    ledger.mark_submitted(intent)
    backend.fail_next("reconcile_intent", RuntimeError("unavailable"))
    report = h.cleanup_resources(ledger, backend)
    assert not report.ok
    assert ref in backend.refs
    assert any("reconcile" in item for item in report.unresolved)


# --- T030: S3.7/S3.8 offline acceptance checks -----------------------------


def test_sandbox_preflight_blank_credentials_skip_before_lookup(tmp_path):
    env = _sandbox_env(tmp_path, **{h.READONLY_TOKEN_KEY: "   "})
    primary = FakeApi()
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    with pytest.raises(h.LiveSkip) as excinfo:
        h.authorize_sandbox(
            env=env,
            primary_api=primary,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    assert "API_TEST_TOKEN" in str(excinfo.value)
    assert TOKEN_A not in str(excinfo.value)
    assert primary.calls == [] and setup.calls == []


def test_leak_failure_under_pytest_showlocals_omits_secret_and_material(
    tmp_path,
):
    secret = "pytest-showlocals-secret-value-7731"
    captured = "captured-material-value-8824"
    test_file = tmp_path / "test_leak_display.py"
    test_file.write_text(
        "import os\n"
        "import kuper_live_harness as h\n"
        "\n"
        "def test_leak_display():\n"
        "    token = h.Secret(os.environ['LEAK_DISPLAY_SECRET'])\n"
        "    channels = {\n"
        "        'stdout': h.PrivateText(os.environ['LEAK_DISPLAY_CAPTURE']),\n"
        "    }\n"
        "    h.assert_no_token_leaks(channels, [token])\n",
        encoding="utf-8",
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTEST_ADDOPTS", "KUPER_RUN_LIVE_E2E"}
    }
    env["PYTHONPATH"] = os.pathsep.join(
        [str(REPO_ROOT / "tests" / "e2e"), str(SRC_DIR)]
        + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
    )
    env["LEAK_DISPLAY_SECRET"] = secret
    env["LEAK_DISPLAY_CAPTURE"] = f"captured {secret} {captured}"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-l",
            "--showlocals",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "--basetemp",
            str(tmp_path / "basetemp"),
            str(test_file),
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert secret not in output
    assert captured not in output


def test_rejected_targets_never_reach_a_write_api(tmp_path):
    env = _sandbox_env(tmp_path, **{h.SANDBOX_PROJECT_ID_ENV: "0"})
    primary = FakeApi()
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    with pytest.raises(h.AuthorizationError):
        h.authorize_sandbox(
            env=env,
            primary_api=primary,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    assert primary.calls == []
    assert setup.calls == []
    env = _sandbox_env(tmp_path)
    primary = FakeApi()
    setup = FakeApi(user={"id": 1, "email": "dev@example.com", "username": "dev"})
    with pytest.raises(h.AuthorizationError):
        h.authorize_sandbox(
            env=env,
            primary_api=primary,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    for call in primary.calls + setup.calls:
        assert call[0] in {"project_by_path", "project_by_id", "user"}


def test_cleanup_unknown_mr_state_is_unresolved_and_never_written():
    backend = FakeBackend()
    ledger = _ledger()
    backend.mrs[31] = {"state": "mystery"}
    _own_mr(
        ledger,
        31,
        source="kuper-e2e/run1/case1-source",
        target="kuper-e2e/run1/case1-target",
    )
    report = h.cleanup_resources(ledger, backend)
    assert not report.ok
    assert ("close_merge_request", 31) not in backend.calls
    assert any("MR !31" in item for item in report.unresolved)


# --- Phase 7 convergence regressions (T041-T047) ---------------------------


def _commit_block(sha: str, branch: str, url: str, date: str, message: str) -> str:
    return (
        '<article class="commit">\n'
        f'  <h3 class="commit-subject"><a href="{html.escape(url, quote=True)}" '
        f'target="_blank" rel="noopener noreferrer">'
        f"{html.escape(message, quote=True)}</a></h3>\n"
        '  <div class="commit-summary">\n'
        '    <div class="commit-meta">\n'
        f"      <span><strong>SHA:</strong> {html.escape(sha, quote=True)}</span>\n"
        f"      <span><strong>Branch:</strong> {html.escape(branch, quote=True)}</span>\n"
        f"      <span><strong>Date:</strong> {html.escape(date, quote=True)}</span>\n"
        "    </div>\n"
        '    <div class="detail-state"><strong>Optional detail:</strong> '
        "Not requested</div>\n"
        "  </div>\n"
        '  <details class="commit-details">\n'
        "    <summary>Details and Diff</summary>\n"
        '    <pre class="diff-body">diff</pre>\n'
        "  </details>\n"
        "</article>\n"
    )


def _report_document(blocks: list[str]) -> str:
    return (
        "<!DOCTYPE html><html><head><title>Report</title></head><body>"
        "<h1>Report title</h1>" + "".join(blocks) + "</body></html>"
    )


def test_terminal_summary_table_mode_reconciles_with_report_blocks():
    sha = "a" * 40
    url = f"https://gitlab.com/team/repo/-/commit/{sha}"
    stdout = (
        "Report period: 2026-12-23 to 2026-12-23 (UTC)\n"
        "Coverage status: complete\n"
        f"2026-12-23 10:00  |  {sha[:8]}  |  kuper-e2e/run1/x  |  {url}  |  "
        "'Qualifying commit'\n"
        "Report generated: /tmp/commit_report_dev_1.html\n"
    )
    summary = h.parse_terminal_summary(stdout)
    assert len(summary.rows) == 1
    assert summary.report_urls == ()
    report_html = _report_document(
        [
            _commit_block(
                sha[:8],
                "kuper-e2e/run1/x",
                url,
                "2026-12-23 10:00",
                "Qualifying commit",
            )
        ]
    )
    rows = h.reconcile_report_rows(summary, report_html)
    assert len(rows) == 1
    assert rows[0].short_sha == sha[:8]
    assert rows[0].url == url
    mismatched = _report_document(
        [
            _commit_block(
                sha[:8],
                "kuper-e2e/run1/x",
                url + "-other",
                "2026-12-23 10:00",
                "Qualifying commit",
            )
        ]
    )
    with pytest.raises(h.LiveCheckError):
        h.reconcile_report_rows(summary, mismatched)


def test_terminal_summary_report_mode_urls_reconcile_with_report_blocks():
    sha_one = "a" * 40
    sha_two = "b" * 40
    url_one = f"https://gitlab.com/team/repo/-/commit/{sha_one}"
    url_two = f"https://gitlab.com/team/repo/-/commit/{sha_two}"
    stdout = (
        "Report period: 2026-12-23 to 2026-12-23 (UTC)\n"
        "Coverage status: complete\n"
        "\n===> REPOSITORY: team/repo\n"
        f"{url_one}\n"
        f"{url_two}\n"
        "\nReport generated: /tmp/commit_report_dev_1.html\n"
    )
    summary = h.parse_terminal_summary(stdout)
    assert summary.rows == ()
    assert summary.report_urls == (url_one, url_two)
    report_html = _report_document(
        [
            _commit_block(
                sha_one[:8], "kuper-e2e/run1/a", url_one, "2026-12-23 10:00", "One"
            ),
            _commit_block(
                sha_two[:8], "kuper-e2e/run1/b", url_two, "2026-12-23 10:01", "Two"
            ),
        ]
    )
    rows = h.reconcile_report_rows(summary, report_html)
    assert [row.short_sha for row in rows] == [sha_one[:8], sha_two[:8]]
    assert [row.url for row in rows] == [url_one, url_two]
    assert rows[0].date == "2026-12-23 10:00"
    missing_block = _report_document(
        [
            _commit_block(
                sha_one[:8], "kuper-e2e/run1/a", url_one, "2026-12-23 10:00", "One"
            )
        ]
    )
    with pytest.raises(h.LiveCheckError):
        h.reconcile_report_rows(summary, missing_block)
    empty_summary = h.parse_terminal_summary(
        "Coverage status: complete\n"
        "No qualifying commits found within the verified scope.\n"
    )
    assert h.reconcile_report_rows(empty_summary, _report_document([])) == ()
    with pytest.raises(h.LiveCheckError):
        h.reconcile_report_rows(empty_summary, report_html)


def test_packaged_renderer_report_rows_reconcile_as_report_mode_urls(tmp_path):
    from kuper.gitlab_activity import KuperOutput

    sha_one = "a" * 40
    sha_two = "b" * 40
    url_one = f"https://gitlab.example/team/one/-/commit/{sha_one}?x=1&y=2"
    url_two = f"https://gitlab.example/team/two/-/commit/{sha_two}"
    commits = [
        {
            "sha": sha_one,
            "short_sha": "abc12345",
            "repo_name": "team/one",
            "branch": "main",
            "date": "2026-12-23 09:00",
            "message": 'First <b>& "quoted" subject',
            "url": url_one,
            "diff": "",
            "detail": "not_requested",
        },
        {
            "sha": sha_two,
            "short_sha": "abc12345",
            "repo_name": "team/one",
            "branch": "feature/x",
            "date": "2026-12-23 09:30",
            "message": "Second subject with same short id",
            "url": url_two,
            "diff": "",
            "detail": "not_requested",
        },
        {
            "sha": "c" * 40,
            "short_sha": "def67890",
            "repo_name": "team/two",
            "branch": "main",
            "date": "2026-12-23 10:00",
            "message": "Third subject Zażółć",
            "url": f"https://gitlab.example/team/two/-/commit/{'c' * 40}",
            "diff": "",
            "detail": "not_requested",
        },
    ]
    report_path = KuperOutput().generate_report(
        commits,
        "Harness rows",
        str(tmp_path / "report.html"),
        secret="harness-token-0001",
    )
    report_html = report_path.read_text(encoding="utf-8")
    rows = h.report_rows(report_html)
    assert report_html.count('<article class="commit">') == len(commits)
    assert [
        (row.short_sha, row.branch, row.url, row.date, row.message) for row in rows
    ] == [
        (
            commit["short_sha"],
            commit["branch"],
            commit["url"],
            commit["date"],
            commit["message"],
        )
        for commit in commits
    ]

    terminal_lines = [
        "Report period: 2026-12-23 to 2026-12-23 (UTC)",
        "Coverage status: complete",
        "===> REPOSITORY: team/one",
        url_one,
        url_two,
        f"https://gitlab.example/team/two/-/commit/{'c' * 40}",
        f"Report generated: {report_path}",
    ]
    summary = h.parse_terminal_summary("\n".join(terminal_lines) + "\n")
    assert summary.rows == ()
    assert len(summary.report_urls) == len(commits)
    reconciled = h.reconcile_report_rows(summary, report_html)
    assert reconciled == rows

    legacy_markup = report_html.replace(
        '<article class="commit">', '<div class="commit">'
    ).replace("</article>", "</div>")
    with pytest.raises(h.LiveCheckError):
        h.report_rows(legacy_markup)


def test_sandbox_preflight_rejects_oversized_project_id_safely(tmp_path):
    oversized = "9" * 5000
    env = _sandbox_env(tmp_path, **{h.SANDBOX_PROJECT_ID_ENV: oversized})
    primary = FakeApi()
    setup = FakeApi(user={"id": 2, "email": "sa@example.com", "username": "sa"})
    with pytest.raises(h.AuthorizationError) as excinfo:
        h.authorize_sandbox(
            env=env,
            primary_api=primary,
            setup_api=setup,
            dotenv_path=_missing_dotenv(tmp_path),
        )
    assert "positive decimal project ID" in str(excinfo.value)
    assert primary.calls == [] and setup.calls == []


def test_gitlab_rest_rejects_oversized_pagination_pages_safely():
    token = h.Secret(TOKEN_A)
    sender_calls: list[dict] = []

    def sender(**kwargs):
        sender_calls.append(kwargs)
        return RestResponse(
            200,
            [{"id": 1}],
            url="https://gitlab.com/api/v4/events",
            headers={"X-Next-Page": "9" * 5000},
        )

    rest = h.GitLabRest(token, sender=sender, pacer=_NoPacing())
    events = rest.list_events(max_pages=5)
    assert len(events) == 1
    assert len(sender_calls) == 1

    sender_calls.clear()

    def mr_sender(**kwargs):
        sender_calls.append(kwargs)
        return RestResponse(
            200,
            [{"iid": 1}],
            url="https://gitlab.com/api/v4/projects/77/merge_requests",
            headers={"X-Next-Page": "9" * 5000},
        )

    merge_requests = h.GitLabRest(
        token, sender=mr_sender, pacer=_NoPacing()
    ).list_merge_requests(77)
    assert len(merge_requests) == 1
    assert len(sender_calls) == 1


def test_harness_request_pacing_uses_rolling_three_start_window():
    clock = FakeClock()
    pacer = h.RequestPacer(clock=clock.monotonic, sleeper=clock.sleep)
    starts = []
    for _ in range(7):
        pacer.wait()
        starts.append(clock.monotonic())
    assert starts == [0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 2.0]


def test_gitlab_rest_waits_on_pacer_before_each_request():
    class CountingPacer:
        def __init__(self):
            self.waits = 0

        def wait(self):
            self.waits += 1

    pacer = CountingPacer()
    token = h.Secret(TOKEN_A)
    rest = h.GitLabRest(
        token,
        sender=lambda **kwargs: RestResponse(
            200, {"id": 77}, url="https://gitlab.com/api/v4/user"
        ),
        pacer=pacer,
    )
    rest.get_user()
    assert pacer.waits == 1


def test_harness_pacer_waits_for_active_collector_gate():
    gate = h.CollectorGate()
    clock = FakeClock()
    pacer = h.RequestPacer(clock=clock.monotonic, sleeper=clock.sleep, gate=gate)
    gate.acquire()
    release_thread = threading.Thread(target=lambda: (time.sleep(0.05), gate.release()))
    release_thread.start()
    started = time.monotonic()
    pacer.wait()
    elapsed = time.monotonic() - started
    release_thread.join(timeout=5)
    assert elapsed >= 0.03


class _NoWritesApi:
    def __init__(self, branch_result=None):
        self.branch_result = branch_result
        self.reads: list[str] = []
        self.write_calls = 0

    def get_branch(self, branch):
        self.reads.append(branch)
        return self.branch_result


def test_new_branch_guard_rejects_default_protected_existing_before_write():
    branch = "kuper-e2e/run1/case1-new"
    api = _NoWritesApi()
    with pytest.raises(h.AuthorizationError):
        h.validate_new_branch_target(
            branch,
            run_id="run1",
            default_branch=branch,
            get_branch=api.get_branch,
        )
    assert api.reads == [] and api.write_calls == 0
    with pytest.raises(h.AuthorizationError):
        h.validate_new_branch_target(
            branch,
            run_id="run1",
            default_branch="main",
            get_branch=api.get_branch,
            protected_refs=(branch,),
        )
    assert api.reads == [] and api.write_calls == 0
    api.branch_result = {"commit": {"id": "a" * 40}}
    with pytest.raises(h.AuthorizationError):
        h.validate_new_branch_target(
            branch,
            run_id="run1",
            default_branch="main",
            get_branch=api.get_branch,
        )
    assert api.reads == [branch] and api.write_calls == 0
    api.branch_result = None
    assert (
        h.validate_new_branch_target(
            branch,
            run_id="run1",
            default_branch="main",
            get_branch=api.get_branch,
        )
        == branch
    )
    assert api.write_calls == 0


def test_owned_branch_write_guard_rejects_protected_moved_default_refs():
    ref = "refs/heads/kuper-e2e/run1/case1-x"
    head = "a" * 40
    api = _NoWritesApi({"commit": {"id": head}, "protected": True})
    with pytest.raises(h.AuthorizationError):
        h.validate_owned_branch_write(
            ref, run_id="run1", expected_tip=head, get_branch=api.get_branch
        )
    api.branch_result = {"commit": {"id": "b" * 40}, "protected": False}
    with pytest.raises(h.AuthorizationError):
        h.validate_owned_branch_write(
            ref, run_id="run1", expected_tip=head, get_branch=api.get_branch
        )
    api.branch_result = None
    with pytest.raises(h.AuthorizationError):
        h.validate_owned_branch_write(
            ref, run_id="run1", expected_tip=head, get_branch=api.get_branch
        )
    api.branch_result = {"commit": {"id": head}, "protected": False}
    assert (
        h.validate_owned_branch_write(
            ref, run_id="run1", expected_tip=head, get_branch=api.get_branch
        )
        == ref
    )
    with pytest.raises(h.AuthorizationError):
        h.validate_owned_branch_write(
            "refs/heads/main",
            run_id="run1",
            expected_tip=head,
            get_branch=api.get_branch,
        )
    assert api.write_calls == 0


def test_ledger_rejects_preexisting_ref_intent_before_any_write():
    preexisting = "refs/heads/kuper-e2e/run1/old"
    ledger = h.SandboxLedger(
        run_id="run1",
        case_id="case1",
        project_id=77,
        preexisting_refs=(preexisting,),
    )
    with pytest.raises(h.AuthorizationError):
        ledger.record_intent("create_ref", ref=preexisting, expected_result="a" * 40)
    assert ledger.intents == []
    assert ledger.resources == {}


def test_read_only_window_explicit_date_uses_one_clock_snapshot_any_date():
    calls: list[int] = []

    def clock():
        calls.append(1)
        return datetime.datetime(2020, 5, 5, 12, 0, tzinfo=datetime.timezone.utc)

    window = h.resolve_read_only_window(
        {h.READONLY_DATE_ENV: "2020-05-04"}, clock=clock
    )
    assert window.start_label == "2020-05-04"
    assert window.end_label == "2020-05-04"
    assert calls == [1]


def test_guarded_child_never_receives_live_tokens_even_from_extras(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("API_TEST_TOKEN", TOKEN_A)
    monkeypatch.setenv("API_E2E_TEST_SA_TOKEN", TOKEN_B)
    fake_root = tmp_path / "fake_modules"
    fake_pkg = fake_root / "kuper"
    fake_pkg.mkdir(parents=True)
    (fake_pkg / "__init__.py").write_text("", encoding="utf-8")
    (fake_pkg / "cli.py").write_text(
        "import json, os\n"
        "def main():\n"
        "    names = ('API_TEST_TOKEN', 'API_E2E_TEST_SA_TOKEN')\n"
        "    path = os.environ['KUPER_E2E_ENV_PROBE']\n"
        "    with open(path, 'w', encoding='utf-8') as handle:\n"
        "        json.dump({name: name in os.environ for name in names}, handle)\n"
        "    return 0\n",
        encoding="utf-8",
    )
    probe_path = tmp_path / "env_probe.json"
    result = h.run_guarded_kuper(
        [],
        allowed_origin="http://127.0.0.1:1",
        run_dir=tmp_path / "run",
        extra_env={
            "PYTHONPATH": str(fake_root),
            "KUPER_E2E_ENV_PROBE": str(probe_path),
            "API_TEST_TOKEN": TOKEN_A,
            "API_E2E_TEST_SA_TOKEN": TOKEN_B,
        },
        timeout_s=30,
    )
    assert result.returncode == 0
    assert result.installed is True
    assert result.violation is False
    probe = json.loads(probe_path.read_text(encoding="utf-8"))
    assert probe == {"API_TEST_TOKEN": False, "API_E2E_TEST_SA_TOKEN": False}


def test_guard_records_commit_scoped_merge_request_lookup_fields():
    policy = h.GuardPolicy(h.GITLAB_ORIGIN)
    sha = "a" * 40
    record = policy.record_for(
        "GET",
        f"{h.GITLAB_ORIGIN}/api/v4/projects/77/repository/commits/{sha}/merge_requests",
    )
    assert record.endpoint_kind == "commit_merge_requests"
    assert record.project_id == 77
    assert record.commit == sha


def test_force_push_args_accept_only_owned_branch_explicit_lease():
    run_id = "run1"
    ref = "refs/heads/kuper-e2e/run1/case-force"
    tip = "a" * 40
    valid = [
        "push",
        f"--force-with-lease={ref}:{tip}",
        "origin",
        f"{ref}:{ref}",
    ]
    assert (
        h.validate_force_push_args(valid, run_id=run_id, ref=ref, expected_tip=tip)
        == valid
    )

    rejected = [
        ["push", "--force", "origin", f"{ref}:{ref}"],
        ["push", "-f", "origin", f"{ref}:{ref}"],
        ["push", "--force-if-includes", "origin", f"{ref}:{ref}"],
        ["push", "--force-with-lease", "origin", f"{ref}:{ref}"],
        ["push", "origin", f"+{ref}:{ref}"],
        ["push", "origin", f"{ref}:{ref}"],
        [
            "push",
            f"--force-with-lease={ref}:{'b' * 40}",
            "origin",
            f"{ref}:{ref}",
        ],
        [
            "push",
            f"--force-with-lease={ref}:{tip}",
            "origin",
            f"{ref}:refs/heads/main",
        ],
        [
            "push",
            f"--force-with-lease={ref}:{tip}",
            "origin",
            f"{ref}:{ref}",
            f"{ref}:{ref}",
        ],
        [
            "push",
            f"--force-with-lease=refs/heads/main:{tip}",
            "origin",
            f"{ref}:{ref}",
        ],
        [
            "push",
            f"--force-with-lease={ref}:{'0' * 40}",
            "origin",
            f"{ref}:{ref}",
        ],
        [
            "push",
            f"--force-with-lease={ref}:abc",
            "origin",
            f"{ref}:{ref}",
        ],
        [
            "push",
            f"--force-with-lease={ref}:{tip}",
            "origin",
            f"refs/heads/main:{ref}",
        ],
        [
            "push",
            f"--force-with-lease={ref}:{tip}",
            "origin",
            "git@kuper-e2e-primary:mrachuta-public/kuper-e2e.git",
        ],
        [
            "fetch",
            f"--force-with-lease={ref}:{tip}",
            "origin",
            f"{ref}:{ref}",
        ],
    ]
    for args in rejected:
        with pytest.raises(h.AuthorizationError):
            h.validate_force_push_args(args, run_id=run_id, ref=ref, expected_tip=tip)

    other_ref = "refs/heads/kuper-e2e/run2/case-force"
    with pytest.raises(h.AuthorizationError):
        h.validate_force_push_args(
            valid, run_id=run_id, ref=other_ref, expected_tip=tip
        )
    with pytest.raises(h.AuthorizationError):
        h.validate_force_push_args(valid, run_id="run2", ref=ref, expected_tip=tip)
    with pytest.raises(h.AuthorizationError):
        h.validate_git_args(valid, run_id=run_id)
