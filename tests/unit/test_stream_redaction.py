"""Unit regressions for terminal stream redaction matching (FR-001/FR-004)."""

import pytest

from kuper import cli as kuper_cli


class RecordingStream:
    def __init__(self, name="sink", log=None, write_result=None):
        self.name = name
        self.writes = []
        self.flushes = 0
        self.closes = 0
        self.log = log
        self.write_result = write_result
        self.closed = False

    @property
    def text(self):
        return "".join(self.writes)

    def write(self, text):
        self.writes.append(text)
        if self.log is not None:
            self.log.append((self.name, text))
        if self.write_result is not None:
            return self.write_result
        return len(text) if isinstance(text, str) else 0

    def flush(self):
        self.flushes += 1

    def close(self):
        self.closes += 1
        self.closed = True


def _state_write(state, sink, text):
    before = len(sink.writes)
    result = state.write(sink, text)
    return result, sink.writes[before:]


def test_ineligible_secrets_leave_original_process_streams_unwrapped(monkeypatch):
    for secret in (None, "", "   ", 123, b"token"):
        out = RecordingStream("out")
        err = RecordingStream("err")
        monkeypatch.setattr(kuper_cli.sys, "stdout", out)
        monkeypatch.setattr(kuper_cli.sys, "stderr", err)

        with kuper_cli._redacted_streams(secret):
            assert kuper_cli.sys.stdout is out
            assert kuper_cli.sys.stderr is err
            assert kuper_cli.sys.stdout.write("token stays literal") == 19
            kuper_cli.sys.stderr.write("token stays literal")

        assert out.writes == ["token stays literal"]
        assert err.writes == ["token stays literal"]


def test_valid_secret_absent_from_text_leaves_text_unchanged():
    out = RecordingStream("out")
    state = kuper_cli._StreamRedactionState("synthetic-absent-token")
    result, emitted = _state_write(state, out, "plain output")
    assert result == len("plain output")
    assert emitted == ["plain output"]
    assert out.text == "plain output"


def test_repeated_and_short_tokens_are_redacted_exactly():
    out = RecordingStream("out")
    state = kuper_cli._StreamRedactionState("ab")
    text = "ab and ab plus AB and cab"
    result, emitted = _state_write(state, out, text)
    assert result == len(text)
    assert "ab" not in out.text
    assert "AB" in out.text
    assert out.text.count("***") == 3

    out2 = RecordingStream("out2")
    state2 = kuper_cli._StreamRedactionState("a")
    state2.write(out2, "banana")
    assert "a" not in out2.text
    assert out2.text.count("***") == 3


def test_same_channel_split_is_redacted_across_writes():
    token = "split-credential-9001"
    out = RecordingStream("out")
    state = kuper_cli._StreamRedactionState(token)
    result1, _ = _state_write(state, out, "safe-before " + token[:7])
    assert result1 == len("safe-before " + token[:7])
    assert token[:7] in out.text
    result2, _ = _state_write(state, out, token[7:] + " safe-after")
    assert result2 == len(token[7:] + " safe-after")
    assert token not in out.text
    assert "safe-before " in out.text
    assert " safe-after" in out.text
    assert "***" in out.text


def test_alternating_two_channel_writes_never_disclose_token():
    for first in ("out", "err"):
        second = "err" if first == "out" else "out"
        log = []
        sinks = {
            "out": RecordingStream("out", log),
            "err": RecordingStream("err", log),
        }
        token = "abcdef-1234"
        state = kuper_cli._StreamRedactionState(token)
        state.write(sinks[first], "pre " + token[:5])
        state.write(sinks[second], token[5:] + " post")

        combined = "".join(text for _, text in log)
        assert token not in sinks["out"].text
        assert token not in sinks["err"].text
        assert token not in combined
        assert "pre " in sinks[first].text
        assert " post" in sinks[second].text
        assert "***" in sinks[second].text
        assert "***" not in sinks[first].text


def test_more_than_two_alternating_writes_are_tracked_in_emission_order():
    log = []
    out = RecordingStream("out", log)
    err = RecordingStream("err", log)
    token = "abcdef"
    state = kuper_cli._StreamRedactionState(token)

    assert state.write(out, "ab") == 2
    assert state.write(err, "cd") == 2
    assert state.write(out, "ef") == 2

    combined = "".join(text for _, text in log)
    assert token not in out.text
    assert token not in err.text
    assert token not in combined
    assert out.text == "ab***"
    assert err.text == "cd"


def test_overlapping_matches_are_resolved_before_forwarding():
    log = []
    out = RecordingStream("out", log)
    err = RecordingStream("err", log)
    token = "aaa"
    state = kuper_cli._StreamRedactionState(token)

    state.write(out, "aa")
    state.write(err, "aa")

    assert token not in out.text
    assert token not in err.text
    assert token not in "".join(text for _, text in log)
    assert out.text == "aa"
    assert err.text == "***"


def test_completion_followed_by_text_and_another_token_in_same_write():
    out = RecordingStream("out")
    log = []
    out.log = log
    token = "abc"
    state = kuper_cli._StreamRedactionState(token)

    state.write(out, "ab")
    result = state.write(out, "cXYZabc")

    assert result == len("cXYZabc")
    assert token not in out.text
    assert "XYZ" in out.text
    assert out.text.count("***") == 2
    assert token not in "".join(text for _, text in log)


def test_proper_prefix_survives_unrelated_other_channel_then_completion():
    log = []
    out = RecordingStream("out", log)
    err = RecordingStream("err", log)
    token = "abcdef"
    state = kuper_cli._StreamRedactionState(token)

    state.write(out, "out " + token[:3])
    state.write(err, "unrelated")
    state.write(out, token[3:] + " after")

    assert token not in out.text
    assert token not in err.text
    assert token not in "".join(text for _, text in log)
    assert "out abc*** after" in out.text
    assert err.text == "unrelated"
    assert "unrelated" not in out.text


class MinimalSink:
    """Sink with only write() and an attribute used for delegation."""

    def __init__(self, marker="minimal"):
        self.writes = []
        self.marker = marker

    @property
    def text(self):
        return "".join(self.writes)

    def write(self, text):
        self.writes.append(text)
        return len(text) if isinstance(text, str) else 0


class CloseRecordingSink(RecordingStream):
    def __init__(self, name="sink", log=None, close_result="closed"):
        super().__init__(name, log)
        self.close_result = close_result

    def close(self):
        self.closes += 1
        self.closed = True
        return self.close_result


class RejectingNonStringSink:
    def __init__(self):
        self.received = []
        self.writes = []

    def write(self, data):
        self.received.append(data)
        if not isinstance(data, str):
            raise TypeError("write() argument must be str")
        self.writes.append(data)
        return len(data)


def test_writelines_items_are_individual_writes_without_separators():
    sink = MinimalSink()
    token = "abcdef"
    stream = kuper_cli._RedactingTextStream(sink, token)

    assert stream.write("") == 0
    assert sink.writes == []
    assert stream.writelines(["a", "", token[:2], token[2:]]) is None

    assert sink.writes == ["a", "ab", "***"]
    assert token not in sink.text
    assert "a" + "ab" + "***" == sink.text


def test_flush_preserves_matching_context_between_chunks():
    out = RecordingStream("out")
    token = "abcdef"
    stream = kuper_cli._RedactingTextStream(out, token)

    stream.write("pre " + token[:3])
    stream.flush()
    stream.write(token[3:] + " after")
    stream.flush()

    assert out.flushes == 2
    assert token not in out.text
    assert "pre " in out.text
    assert " after" in out.text
    assert "***" in out.text


def test_unmatched_prefix_delivered_once_without_spurious_marker(monkeypatch):
    out = RecordingStream("out")
    err = RecordingStream("err")
    token = "abcdef"
    monkeypatch.setattr(kuper_cli.sys, "stdout", out)
    monkeypatch.setattr(kuper_cli.sys, "stderr", err)

    with kuper_cli._redacted_streams(token):
        kuper_cli.sys.stdout.write("prefix abc")
        kuper_cli.sys.stdout.flush()

    assert kuper_cli.sys.stdout is out
    assert kuper_cli.sys.stderr is err
    assert out.text == "prefix abc"
    assert out.text.count("prefix abc") == 1
    assert "***" not in out.text
    assert err.writes == []
    assert out.flushes >= 1


def test_close_seals_one_channel_without_exposing_other_completion():
    out = RecordingStream("out")
    err = RecordingStream("err")
    token = "abcdef"
    state = kuper_cli._StreamRedactionState(token)
    stdout = kuper_cli._RedactingTextStream(out, token, state)
    stderr = kuper_cli._RedactingTextStream(err, token, state)

    stdout.write("ab")
    stdout.close()
    stderr.write("cdef")

    assert out.closes == 1
    assert token not in out.text
    assert token not in err.text
    assert token not in out.text + err.text
    assert "***" in err.text


def test_close_is_forwarded_when_supported_and_absent_is_tolerated():
    supported = CloseRecordingSink()
    wrapper = kuper_cli._RedactingTextStream(supported, "synthetic-token")
    assert wrapper.close() == "closed"
    assert supported.closes == 1

    unsupported = MinimalSink()
    wrapper2 = kuper_cli._RedactingTextStream(unsupported, "synthetic-token")
    assert wrapper2.close() is None
    assert wrapper2.marker == "minimal"
    assert wrapper2.writelines(["x"]) is None
    assert unsupported.text == "x"


def test_context_exit_restores_streams_without_losing_or_duplicating_text(monkeypatch):
    out = RecordingStream("out")
    err = RecordingStream("err")
    monkeypatch.setattr(kuper_cli.sys, "stdout", out)
    monkeypatch.setattr(kuper_cli.sys, "stderr", err)
    token = "abcdef"

    with kuper_cli._redacted_streams(token):
        wrapped_out = kuper_cli.sys.stdout
        wrapped_err = kuper_cli.sys.stderr
        wrapped_out.write("safe abc")
        wrapped_err.write("err text")
        assert wrapped_out is not out
        assert wrapped_err is not err

    assert kuper_cli.sys.stdout is out
    assert kuper_cli.sys.stderr is err
    assert out.text.count("safe abc") == 1
    assert err.text == "err text"
    assert "***" not in out.text + err.text
    assert out.flushes >= 1
    assert err.flushes >= 1


class EchoSink:
    def __init__(self, result=None, raises=None):
        self.received = []
        self.result = result
        self.raises = raises

    def write(self, data):
        self.received.append(data)
        if self.raises is not None:
            raise self.raises
        return self.result


def test_non_string_write_is_forwarded_unchanged_with_underlying_result():
    obj = object()
    sink = EchoSink(result=7)
    wrapper = kuper_cli._RedactingTextStream(sink, "synthetic-token")

    assert wrapper.write(obj) == 7
    assert sink.received == [obj]
    assert sink.received[0] is obj


def test_underlying_non_string_rejection_preserves_tracking():
    token = "abcdef"
    sink = RejectingNonStringSink()
    wrapper = kuper_cli._RedactingTextStream(sink, token)

    obj = object()
    with pytest.raises(TypeError, match="write\\(\\) argument must be str"):
        wrapper.write(obj)
    assert sink.received[0] is obj

    wrapper.write(token[:2])
    wrapper.write(token[2:])
    assert token not in "".join(sink.writes)
    assert "***" in "".join(sink.writes)


def test_record_empty_text_does_not_write_or_change_tails():
    out = RecordingStream("out")
    state = kuper_cli._StreamRedactionState("synthetic-token")
    assert state._record(out, "") is None
    assert out.writes == []
    assert state._tails == {}
    assert state._global_tail == ""


def test_state_write_non_string_delegates_unchanged():
    sink = EchoSink(result=5)
    obj = object()
    state = kuper_cli._StreamRedactionState("synthetic-token")
    assert state.write(sink, obj) == 5
    assert sink.received == [obj]
    assert sink.received[0] is obj


def test_crossing_marker_exhaustion_withholds_completion(monkeypatch):
    from kuper import redaction

    monkeypatch.setattr(redaction, "NAMED_MARKERS", ())
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)
    token = "abcdef"
    out = RecordingStream("out")
    state = kuper_cli._StreamRedactionState(token)

    state.write(out, "ab")
    result = state.write(out, "cdef")

    assert result == 4
    assert out.text == "ab"
    assert token not in out.text


def test_redact_text_exhaustion_withholds_remaining_write(monkeypatch):
    from kuper import redaction

    monkeypatch.setattr(redaction, "NAMED_MARKERS", ())
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)
    token = "abcdef"
    out = RecordingStream("out")
    state = kuper_cli._StreamRedactionState(token)

    result = state.write(out, "x abcdef y")

    assert result == len("x abcdef y")
    assert out.writes == []
    assert token not in out.text


def test_remainder_marker_avoids_delivered_prefix_recreation():
    out = RecordingStream("out")
    token = "*["
    state = kuper_cli._StreamRedactionState(token)

    state.write(out, "*")
    result, emitted = _state_write(state, out, token + "x")

    assert result == len(token + "x")
    assert emitted == ["REDACTEDx"]
    assert out.text == "*REDACTEDx"
    assert token not in out.text
    assert "x" in out.text


def test_remainder_marker_respects_other_channel_emission_tail():
    log = []
    out = RecordingStream("out", log)
    err = RecordingStream("err", log)
    token = "x*["
    state = kuper_cli._StreamRedactionState(token)

    state.write(out, "x*")
    result, emitted = _state_write(state, err, token + "y")

    assert result == len(token + "y")
    assert emitted == ["REDACTEDy"]
    assert out.text == "x*"
    assert err.text == "REDACTEDy"
    assert token not in out.text
    assert token not in err.text
    assert token not in "".join(text for _, text in log)
