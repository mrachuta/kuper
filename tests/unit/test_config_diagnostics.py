"""Unit regressions for rejected-configuration candidate recovery (FR-006)."""

import pytest
from support import patch_redaction_markers

from kuper import gitlab_activity as activity
from kuper import redaction


def test_decode_quoted_scalar_double_single_escaped_and_fallback(monkeypatch):
    decode = activity._decode_quoted_scalar

    assert decode("line\\nnext", '"') == "line\nnext"
    assert decode("x\\u0065y", '"') == "xey"
    assert decode('a\\"b', '"') == 'a"b'
    assert decode("s3cr''et", "'") == "s3cr'et"
    assert decode("plain'value", "'") == "plain'value"
    # YAML rejects the escape, so the unicode_escape fallback is used.
    assert decode("bad\\q", '"') == "bad\\q"

    def fail_decode(content, encoding):
        raise UnicodeError("cannot decode")

    monkeypatch.setattr(activity.codecs, "decode", fail_decode)
    assert decode("bad\\q", '"') == "bad\\q"
    assert decode("unterminated", '"') == "unterminated"


def test_raw_token_key_candidates_plain_quoted_escaped_and_unrelated_keys():
    raw = activity._raw_token_key_candidates

    assert raw("token: alpha\n") == ["alpha"]
    assert raw('"token": "a\\"b"\n') == ['a\\"b', 'a"b']
    assert raw("'token': 's3cr''et'\n") == ["s3cr''et", "s3cr'et"]
    assert raw('"tok\\u0065n": "hidden"\n') == ["hidden"]
    assert raw('token: "abc\n') == ["abc"]
    assert raw('"tokenizer": "value"\n') == []
    assert raw('"not token": "value"\n') == []
    assert raw("excludes: [token]\n") == []


def test_raw_scalar_values_quoted_unterminated_and_block_indicators():
    values = activity._raw_scalar_values

    assert values('"a\\"b" rest') == ['a\\"b', 'a"b']
    assert values("'it''s'") == ["it''s", "it's"]
    assert values("'unterminated") == ["unterminated"]
    assert values('"unterminated') == ["unterminated"]
    assert values("| stuff") == []
    assert values(">") == []
    assert values("|") == []
    assert values("alpha # comment") == ["alpha"]
    assert values("") == []
    assert values("   ") == []


def test_config_secret_candidates_block_flow_explicit_anchor_and_duplicates():
    raw = (
        'token: "alpha"\n'
        'flow: {token: "beta"}\n'
        "anchors:\n"
        '  - &a token: "gamma"\n'
        "explicit:\n"
        "  ? token\n"
        '  : "delta"\n'
        'duplicate: token: "alpha"\n'
    )
    candidates = activity._config_secret_candidates(raw)
    assert len(candidates) == len(set(candidates))
    assert candidates == sorted(candidates, key=len, reverse=True)
    for expected in ("alpha", "beta", "gamma", "delta"):
        assert expected in candidates


def test_config_secret_candidates_multiline_block_and_folded_portions():
    literal = activity._config_secret_candidates("token: |\n  line one\n  line two\n")
    assert "line one\nline two\n" in literal
    assert "line one" in literal
    assert "line two" in literal

    folded = activity._config_secret_candidates(
        "token: >\n  folded one\n  folded two\n"
    )
    assert "folded one" in folded
    assert "folded two" in folded
    assert any("folded one folded two" in candidate for candidate in folded)

    assert activity._config_secret_candidates("token: |\n") == []
    assert activity._config_secret_candidates("token: >\n") == []
    assert activity._config_secret_candidates("token: |-\n") == []
    assert activity._config_secret_candidates("token: >+\n") == []


def test_config_secret_candidates_broken_scalars_and_scanner_stops():
    candidates = activity._config_secret_candidates('token: "unterminated\n')
    assert "unterminated" in candidates
    assert activity._config_secret_candidates("token:\nexcludes: []\n") == []
    assert activity._config_secret_candidates("excludes: [token]\n") == []
    # A parse failure after the token value was scanned still retains it.
    stopped = activity._config_secret_candidates(
        'token: "scanned-secret"\nexcludes: [unclosed\n'
    )
    assert "scanned-secret" in stopped
    # A broken quoted scalar before the token uses the pattern fallback.
    early = activity._config_secret_candidates('token: "before\\qsecret"\n: :\n')
    assert any("before" in candidate for candidate in early)


def test_raw_document_candidates_are_unique_and_ordered():
    raw = "'single-secret' \"double-secret\" token: 'single-secret' @bad\n"
    result = activity._raw_document_candidates(raw)

    assert len(result) == len(set(result))
    assert result == redaction.ordered_secrets(result)
    assert "single-secret" in result
    assert "double-secret" in result
    assert "'single-secret'" not in result
    assert result
    assert len(result[0]) == max(len(value) for value in result)


def test_with_position_adds_safe_position_and_keeps_positionless_variant():
    assert activity._with_position(["bad body"], "") == ["bad body"]
    assert activity._with_position(["bad body"], " (line 2, column 3)") == [
        "bad body (line 2, column 3)",
        "bad body",
    ]


def test_safe_config_message_checks_prefix_body_and_separator_boundaries():
    assert activity._safe_config_message("bad body", []) == "Error: bad body"
    assert (
        activity._safe_config_message(["safe body"], [], prefixes=("Good",))
        == "Good: safe body"
    )
    prefix_collision = activity._safe_config_message(
        ["safe body"], ["Error"], prefixes=("Error", "Configuration error")
    )
    assert "Error" not in prefix_collision
    assert prefix_collision.startswith("Configuration error: safe body")

    body_collision = activity._safe_config_message(
        ["bad Error body", "safe body"],
        ["Error"],
        prefixes=("Error", "Invalid configuration"),
    )
    assert body_collision == "Invalid configuration: safe body"

    separator = activity._safe_config_message(
        ["safe body"], [": "], prefixes=("Error",)
    )
    assert separator is not None
    assert ": " not in separator
    assert "safe" in separator and "body" in separator

    multi = activity._safe_config_message(
        ["safe body"], ["safe", "body"], prefixes=("Error",)
    )
    assert multi is not None
    assert "safe" not in multi
    assert "body" not in multi


def test_safe_config_message_suppresses_when_substitution_exhausted(monkeypatch):
    from kuper import redaction

    patch_redaction_markers(monkeypatch)

    assert (
        activity._safe_config_message(["TOKEN body"], ["TOKEN"], prefixes=("Error",))
        is None
    )
    assert (
        activity._safe_config_message(
            ["TOKEN body"], ["Error", "TOKEN"], prefixes=("Error",)
        )
        is None
    )


class _Mark:
    def __init__(self, line, column):
        self.line = line
        self.column = column


class _ParserError(activity.yaml.YAMLError):
    def __init__(self, mark):
        self.problem_mark = mark


class _FakeYaml:
    def __init__(self, mark):
        self.mark = mark

    def safe_load(self, raw_config):
        raise _ParserError(self.mark)


def _write_config(tmp_path, contents):
    path = tmp_path / "config.yaml"
    path.write_text(contents, encoding="utf-8")
    return str(path)


def test_get_config_position_safe_colliding_absent_and_unusable(
    monkeypatch, tmp_path, capsys
):
    token = "line-token-1801"
    path = _write_config(tmp_path, f'token: "{token}"\n@bad\n')

    service = activity.KuperService()
    service.yaml_module = _FakeYaml(_Mark(1, 2))
    with pytest.raises(SystemExit) as exc:
        service.get_config(path)
    assert exc.value.code == 1 or (
        isinstance(exc.value.code, str) and exc.value.code.strip()
    )
    message = str(exc.value)
    assert token not in message
    assert "invalid YAML" in message
    assert "(line 2, column 3)" in message
    captured = capsys.readouterr()
    assert token not in captured.out + captured.err

    colliding_token = "line"
    path2 = _write_config(tmp_path, 'token: "line"\n@bad\n')
    service2 = activity.KuperService()
    service2.yaml_module = _FakeYaml(_Mark(1, 2))
    with pytest.raises(SystemExit) as exc:
        service2.get_config(path2)
    message = str(exc.value)
    assert colliding_token not in message
    assert "invalid YAML" in message
    assert "column" not in message and "(line" not in message

    service3 = activity.KuperService()
    service3.yaml_module = _FakeYaml(None)
    with pytest.raises(SystemExit) as exc:
        service3.get_config(path)
    message = str(exc.value)
    assert token not in message
    assert "invalid YAML" in message
    assert "line" not in message and "column" not in message

    service4 = activity.KuperService()
    service4.yaml_module = _FakeYaml(_Mark(None, -1))
    with pytest.raises(SystemExit) as exc:
        service4.get_config(path)
    message = str(exc.value)
    assert token not in message
    assert "invalid YAML" in message
    assert "line" not in message and "column" not in message

    service5 = activity.KuperService()
    service5.yaml_module = _FakeYaml(_Mark(True, 2))
    with pytest.raises(SystemExit) as exc:
        service5.get_config(path)
    message = str(exc.value)
    assert token not in message
    assert "line" not in message and "column" not in message


def test_get_config_suppresses_diagnostic_when_no_wording_safe(
    monkeypatch, tmp_path, capsys
):
    path = _write_config(tmp_path, 'token: "secret-value"\nexcludes: repo-a\n')
    service = activity.KuperService()

    monkeypatch.setattr(activity, "_safe_config_message", lambda *args, **kwargs: None)
    with pytest.raises(SystemExit) as exc:
        service.get_config(path)
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""

    path_missing = _write_config(tmp_path, "excludes: []\n")
    with pytest.raises(SystemExit) as exc:
        service.get_config(path_missing)
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_parse_position_negative_mark_is_positionless(tmp_path):
    token = "negative-mark-1811"
    path = _write_config(tmp_path, f'token: "{token}"\n@bad\n')
    service = activity.KuperService()
    service.yaml_module = _FakeYaml(_Mark(-1, 0))

    with pytest.raises(SystemExit) as exc:
        service.get_config(path)
    message = str(exc.value)
    assert token not in message
    assert "invalid YAML" in message
    assert "line" not in message and "column" not in message


def test_raw_scalar_values_empty_bare_value():
    assert activity._raw_scalar_values(",x") == []


# --- Legacy config loader contract (moved from test_kuper_unit) ---


def test_get_config_reads_token_and_excludes(tmp_path):
    service = activity.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        'token: "abc123"\nexcludes:\n  - group/repo\nauthor_emails:\n  - dev@alias.example\n',
        encoding="utf-8",
    )

    config = service.get_config(str(config_path))

    assert config["token"] == "abc123"
    assert config["excludes"] == ["group/repo"]
    assert config["author_emails"] == ["dev@alias.example"]


def test_get_config_exits_when_file_missing(tmp_path, capsys):
    service = activity.KuperService()
    missing_path = tmp_path / "missing.yaml"

    with pytest.raises(SystemExit) as exc:
        service.get_config(str(missing_path))

    captured = capsys.readouterr()
    assert exc.value.code == 1
    assert f"Error: Config file not found at '{missing_path}'" in captured.out


def test_get_config_exits_when_token_missing(tmp_path, capsys):
    service = activity.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text("excludes: []\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        service.get_config(str(config_path))

    captured = capsys.readouterr()
    assert exc.value.code == 1
    assert "Error: 'token' not found in config file." in captured.out


def test_get_config_exits_cleanly_on_invalid_yaml(tmp_path):
    service = activity.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text('token: "abc123"\nexcludes: [repo-a\n', encoding="utf-8")

    with pytest.raises(SystemExit, match="invalid YAML"):
        service.get_config(str(config_path))


def test_get_config_invalid_yaml_does_not_echo_source(tmp_path):
    service = activity.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text('token: "secret-token-yaml-123"\n: :\n', encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        service.get_config(str(config_path))

    message = str(exc.value)
    assert "Error: invalid YAML in config file" in message
    assert "secret-token-yaml-123" not in message
    assert "token: " not in message
    assert ": :" not in message
    assert "***" not in message


def test_get_config_exits_cleanly_when_file_is_empty(tmp_path):
    service = activity.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text("", encoding="utf-8")

    with pytest.raises(SystemExit, match="must contain a YAML mapping"):
        service.get_config(str(config_path))


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ('token: ""\n', "non-empty string"),
        ("token: 123\n", "non-empty string"),
        ("token: valid\nexcludes: repo-a\n", "list of strings"),
        ("token: valid\nexcludes: [repo-a, 123]\n", "list of strings"),
        ("token: valid\nauthor_emails: dev@example.com\n", "list of strings"),
    ],
)
def test_get_config_rejects_invalid_value_types(tmp_path, contents, message):
    service = activity.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(contents, encoding="utf-8")

    with pytest.raises(SystemExit, match=message):
        service.get_config(str(config_path))


@pytest.mark.parametrize("bad_value", ["[" * 5000 + "]" * 5000, "9999-99-99"])
def test_get_config_recursion_and_overflow_diagnostics_are_safe(
    tmp_path, capsys, bad_value
):
    token = "yaml-regex-secret-1999"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(f'token: "{token}"\nother: {bad_value}\n', encoding="utf-8")
    service = activity.KuperService()

    with pytest.raises(SystemExit) as exc:
        service.get_config(str(config_path))

    captured = capsys.readouterr()
    combined = str(exc.value) + captured.out + captured.err
    assert token not in combined
    assert "Traceback" not in combined
    assert "config" in combined or "document" in combined or "file" in combined
