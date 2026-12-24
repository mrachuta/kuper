"""Unit regressions for the shared credential redaction policy (FR-001/FR-002)."""

import pytest

from kuper import redaction
from kuper.gitlab_activity import _redact_config_text, redact_secret_text
from kuper.gitlab_transport import redact_secret_value, redaction_marker


class _NeverStringify:
    def __str__(self):
        raise AssertionError("secret must not be stringified")

    def __repr__(self):
        raise AssertionError("secret must not be represented")


@pytest.mark.parametrize(
    "secret", [None, "", "   ", "\t\n", 123, b"token", ["token"], _NeverStringify()]
)
def test_ineligible_secrets_passthrough_without_stringification(secret):
    text = "keep the token text only"

    assert redaction.is_redactable_secret(secret) is False
    assert redact_secret_text(text, secret) == text
    assert redact_secret_value(text, secret) == text
    assert _redact_config_text(text, [secret]) == text
    assert redaction_marker(secret) is None
    assert redaction.redact_text(text, [secret]) == text


def test_exact_nonblank_matching_is_case_sensitive_and_untrimmed():
    assert redact_secret_text("x Token y", " Token ") == "x***y"
    assert redact_secret_text("token Token TOKEN", "token") == "*** Token TOKEN"
    assert redact_secret_value("banana", "a") == "b***n***n***"
    assert redact_secret_value("abab", "ab") == "******"
    assert redact_secret_text("no match here", "zz") == "no match here"


def test_first_eligible_named_marker_and_star_skip():
    assert redaction_marker("abc") == "***"
    assert redaction_marker("*") == "[REDACTED]"
    assert redaction_marker("***") == "[REDACTED]"
    assert redact_secret_value("x *** y", "***") == "x [REDACTED] y"
    assert redact_secret_text("x * y", "*") == "x [REDACTED] y"


def test_marker_skips_marker_containing_protected_value(monkeypatch):
    monkeypatch.setattr(redaction, "NAMED_MARKERS", ("AA", "BB"))
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)

    assert redaction.redact_text("x A y", ["A"]) == "x BB y"


def test_context_boundary_recreation_is_rejected(monkeypatch):
    monkeypatch.setattr(redaction, "NAMED_MARKERS", ("Z", "Y"))
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)

    # Replacing "Zb" with "Z" leaves the trailing "b", recreating "Zb".
    assert redaction.redact_text("Zbb", ["Zb"]) == "Yb"


def test_private_use_fallback_ascending_skips_active_characters(monkeypatch):
    monkeypatch.setattr(redaction, "NAMED_MARKERS", ())
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE004)

    token = chr(0xE000) + chr(0xE001) + "tok"
    expected = chr(0xE002) * 3
    assert redaction.redact_text("a" + token + "b", [token]) == ("a" + expected + "b")
    assert redaction.marker_candidates([token]).__next__() == expected


def test_exhaustion_is_distinct_from_noop_and_withholds(monkeypatch):
    monkeypatch.setattr(redaction, "NAMED_MARKERS", ())
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)

    assert redaction.redact_text("safe", ["tok"]) == "safe"
    assert redaction.redact_text("tok value", ["tok"]) is None
    assert redact_secret_value("tok value", "tok") == ""
    assert redact_secret_text("tok value", "tok") == ""
    assert _redact_config_text("tok value", ["tok"]) == ""
    assert redaction_marker("tok") is None


def test_multiple_active_candidates_are_all_replaced_and_verified(monkeypatch):
    monkeypatch.setattr(redaction, "NAMED_MARKERS", ("Z",))
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)

    # Longest candidate first ("Za"), then the pre-existing "a" is replaced.
    assert redaction.redact_text("aZa", ["a", "Za"]) == "ZZ"
    # Replacing a candidate must not recreate another active value.
    assert redaction.redact_text("ab", ["ab", "Zb"]) in (None, "Z")


def test_config_text_replaces_all_body_candidates_with_ordered_markers():
    assert _redact_config_text("ab cd", ["ab", "cd"]) == "*** ***"


def test_marker_candidates_empty_and_choose_marker_acceptance(monkeypatch):
    assert list(redaction.marker_candidates([])) == []
    assert redaction.choose_marker(["abc"], accepts=lambda marker: marker != "***") == (
        "[REDACTED]"
    )
    assert redaction.choose_marker(["abc"], accepts=lambda marker: False) is None


def test_context_rejects_marker_introducing_other_active_value(monkeypatch):
    monkeypatch.setattr(redaction, "NAMED_MARKERS", ("Z",))
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)

    # Replacing "ab" with "Z" in "abq" would introduce the active "Zq".
    assert redaction.redact_text("abq", ["ab", "Zq"]) is None
