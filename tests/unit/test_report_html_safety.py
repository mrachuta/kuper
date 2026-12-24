"""Unit regressions for HTML report field rendering and publication safety."""

import traceback
from html.parser import HTMLParser
from pathlib import Path

import pytest

from kuper import gitlab_activity as activity
from kuper.gitlab_activity import KuperOutput, KuperReportError


class RenderedContent(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts = []
        self.attribute_values = []

    def handle_data(self, data):
        self.text_parts.append(data)

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if value is not None:
                self.attribute_values.append(value)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def render(html_text):
    parser = RenderedContent()
    parser.feed(html_text)
    parser.close()
    return parser


def _commit(
    repo_name="team/repo",
    branch="main",
    date="2026-12-22 10:15",
    short_sha="aaaaaaaa",
    message="Ship trustworthy reporting",
    url="https://gitlab.example/team/repo/-/commit/aaaa",
    diff="",
    detail="not_requested",
):
    return {
        "repo_name": repo_name,
        "branch": branch,
        "date": date,
        "short_sha": short_sha,
        "message": message,
        "url": url,
        "diff": diff,
        "detail": detail,
    }


def test_dynamic_fields_and_metadata_redacted_before_escaping(tmp_path):
    token = "dummy-report-token-2201"
    markup = f"<script>alert(\"{token}\") & 'quote'</script>"
    commit = _commit(
        repo_name=f"team/{token}<b>",
        branch=f"branch-{token}-<i>",
        date=f"2026-12-22 {token}",
        short_sha=f"sha-{token}",
        message=f"Subject {token} {markup}",
        url=f"https://gitlab.example/team/repo/-/commit/abc?token={token}&x=1",
        diff=f"+line {token} {markup}",
        detail="available",
    )
    meta = {
        "report_status": f"status {token}",
        "report_status_class": f"cls-{token}",
        "report_period": f"period {token}",
        "report_scope": f"scope {token}",
        "report_gaps": f"gap {token}",
        "report_detail": f"detail {token}",
        "report_zero": f"zero {token}",
        "report_generated": f"generated {token}",
    }

    report = KuperOutput().generate_report(
        [commit],
        f"Report {token} {markup}",
        str(tmp_path / "report.html"),
        report_meta=meta,
        secret=token,
    )
    source = report.read_text(encoding="utf-8")

    assert token not in source
    assert "<script>alert" not in source
    assert "&lt;script&gt;alert" in source
    assert "&amp;" in source

    rendered = render(source)
    rendered_text = "".join(rendered.text_parts)
    assert token not in rendered_text
    assert all(token not in value for value in rendered.attribute_values)
    assert '<script>alert("***")' in rendered_text
    assert "& 'quote'" in rendered_text
    assert any("gitlab.example" in value for value in rendered.attribute_values)


def test_links_validated_and_attributes_are_safe_and_escaped(tmp_path):
    token = "link-token-2202"
    valid = _commit(
        url=f"https://gitlab.example/team/repo/-/commit/abc?token={token}&x=1",
        message="Valid link",
    )
    invalid = _commit(
        short_sha="bbbbbbbb",
        url=f"javascript:alert('{token}')",
        message="Invalid link",
    )

    report = KuperOutput().generate_report(
        [valid, invalid],
        f"Link report {token}",
        str(tmp_path / "links.html"),
        secret=token,
    )
    source = report.read_text(encoding="utf-8")

    assert token not in source
    assert "javascript:" not in source
    assert "token=***&amp;x=1" in source
    rendered = render(source)
    hrefs = [
        value
        for value in rendered.attribute_values
        if value.startswith("https://") or value == "#"
    ]
    assert any("token=***&x=1" in value for value in hrefs)
    assert "#" in hrefs
    assert all(token not in value for value in rendered.attribute_values)


def test_distinct_commits_with_equal_redacted_display_keep_separate_summaries(
    tmp_path,
):
    token = "repo-token-2203"
    first = _commit(
        repo_name=f"team/{token}",
        short_sha="11111111",
        message="First distinct row",
    )
    second = _commit(
        repo_name="team/***",
        short_sha="22222222",
        message="Second distinct row",
    )

    report = KuperOutput().generate_report(
        [first, second],
        f"Equal display {token}",
        str(tmp_path / "rows.html"),
        secret=token,
    )
    source = report.read_text(encoding="utf-8")
    rendered_text = "".join(render(source).text_parts)

    assert token not in source
    assert source.count("<h2>") == 2
    assert source.count("class='repo-block'") == 2
    assert "First distinct row" in rendered_text
    assert "Second distinct row" in rendered_text
    assert "team/***" in rendered_text
    assert source.count("team/***") == 2


def test_unknown_template_slots_stay_literal_and_reserved_meta_keys_do_not_override(
    tmp_path,
):
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "template.html").write_text(
        "<html><body><h1>{{ report_title }}</h1>"
        "{{ unknown_slot }}{{ report_status }}{{ commits }}</body></html>",
        encoding="utf-8",
    )
    (templates / "commit_template.html").write_text(
        "<article>{{ sha }} {{ unknown_commit }}</article>",
        encoding="utf-8",
    )
    token = "slot-token-2204"
    output = KuperOutput(template_dir=templates)

    report = output.generate_report(
        [_commit(short_sha=f"sha-{token}")],
        f"Real title {token}",
        str(tmp_path / "slots.html"),
        report_meta={
            "report_title": f"override {token}",
            "report_status": f"status {token}",
        },
        secret=token,
    )
    source = report.read_text(encoding="utf-8")

    assert token not in source
    assert "{{ unknown_slot }}" in source
    assert "{{ unknown_commit }}" in source
    assert "override" not in source
    assert "Real title ***" in source
    assert "status ***" in source


def _templates(tmp_path, template, commit_template="<article>{{ sha }}</article>"):
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "template.html").write_text(template, encoding="utf-8")
    (templates / "commit_template.html").write_text(commit_template, encoding="utf-8")
    return templates


def _all_files(path):
    return sorted(item for item in Path(path).rglob("*") if item.is_file())


def test_entity_decoded_rendered_text_credential_is_refused(tmp_path):
    token = "secret"
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>" "<p>&#115;ecret</p></body></html>",
    )
    destination = tmp_path / "entity.html"

    with pytest.raises(KuperReportError) as exc:
        KuperOutput(template_dir=templates).generate_report(
            [], "Title", str(destination), secret=token
        )

    message = str(exc.value)
    assert token not in message
    assert "credential" in message
    assert not destination.exists()
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []
    assert _all_files(templates) == [
        templates / "commit_template.html",
        templates / "template.html",
    ]


def test_entity_decoded_rendered_attribute_credential_is_refused(tmp_path):
    token = "attrsecret"
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        '<a href="https://example/?q=&#97;ttrsecret">link</a></body></html>',
    )
    destination = tmp_path / "attribute.html"

    with pytest.raises(KuperReportError) as exc:
        KuperOutput(template_dir=templates).generate_report(
            [], "Title", str(destination), secret=token
        )

    assert token not in str(exc.value)
    assert not destination.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_credential_assembled_only_after_escaping_is_refused(tmp_path):
    token = "a&b"
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "<p>{{ report_scope }}&amp;{{ report_status }}</p></body></html>",
    )
    destination = tmp_path / "assembled.html"

    with pytest.raises(KuperReportError) as exc:
        KuperOutput(template_dir=templates).generate_report(
            [],
            "Title",
            str(destination),
            report_meta={"report_scope": "a", "report_status": "b"},
            secret=token,
        )

    assert token not in str(exc.value)
    assert not destination.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_required_markup_collision_preserves_existing_destination_and_templates(
    tmp_path, monkeypatch
):
    destination = tmp_path / "existing.html"
    destination.write_text("PRE-EXISTING", encoding="utf-8")
    token = "div"
    templates = Path(activity.__file__).resolve().parent / "templates"
    original_templates = {
        name: (templates / name).read_text(encoding="utf-8")
        for name in ("template.html", "commit_template.html")
    }

    with pytest.raises(KuperReportError) as exc:
        KuperOutput().generate_report(
            [_commit(detail="not_requested")],
            f"Title {token}",
            str(destination),
            secret=token,
        )

    assert token not in str(exc.value)
    assert destination.read_text(encoding="utf-8") == "PRE-EXISTING"
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []
    for name, content in original_templates.items():
        assert (templates / name).read_text(encoding="utf-8") == content


def test_successful_publication_stages_atomically(tmp_path, monkeypatch):
    destination = tmp_path / "atomic.html"
    real_replace = activity.os.replace
    destination_states = []

    def checking_replace(source, target):
        destination_states.append(Path(target).exists())
        return real_replace(source, target)

    monkeypatch.setattr(activity.os, "replace", checking_replace)

    report = KuperOutput().generate_report(
        [_commit()], "Atomic report", str(destination), secret="dummy-token-2402"
    )

    assert report == destination.resolve()
    assert destination.exists()
    assert destination_states == [False]
    assert list(tmp_path.glob("*.tmp")) == []


def test_template_read_failure_wording_is_credential_free(tmp_path, monkeypatch):
    token = "read-fail-token-2401"
    real_open = open

    def failing_open(path, *args, **kwargs):
        if str(path).endswith("template.html"):
            raise OSError(f"template denied for {token}")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", failing_open)
    with pytest.raises(KuperReportError) as exc:
        KuperOutput().generate_report(
            [], f"Title {token}", str(tmp_path / "read.html"), secret=token
        )

    message = str(exc.value)
    assert token not in message
    assert "read report templates" in message
    assert not (tmp_path / "read.html").exists()


def test_report_write_and_temp_failures_are_credential_free_and_clean(
    tmp_path, monkeypatch
):
    token = "write-fail-token-2403"

    real_replace = activity.os.replace

    def failing_replace(source, destination):
        raise OSError(f"replace denied for {token}")

    monkeypatch.setattr(activity.os, "replace", failing_replace)
    with pytest.raises(KuperReportError) as exc:
        KuperOutput().generate_report(
            [_commit()], "Title", str(tmp_path / "replace.html"), secret=token
        )
    message = str(exc.value)
    assert token not in message
    assert "write report" in message
    assert list(tmp_path.glob("replace.html*")) == []
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []

    monkeypatch.setattr(activity.os, "replace", real_replace)
    real_named_temp = activity.tempfile.NamedTemporaryFile

    def failing_temp(*args, **kwargs):
        raise OSError(f"no temporary file for {token}")

    monkeypatch.setattr(activity.tempfile, "NamedTemporaryFile", failing_temp)
    with pytest.raises(KuperReportError) as exc:
        KuperOutput().generate_report(
            [_commit()], "Title", str(tmp_path / "temp.html"), secret=token
        )
    message = str(exc.value)
    assert token not in message
    assert "write report" in message
    assert not (tmp_path / "temp.html").exists()
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []
    monkeypatch.setattr(activity.tempfile, "NamedTemporaryFile", real_named_temp)


def test_report_contains_secret_parser_branches_and_fail_closed(monkeypatch):
    assert activity._report_contains_secret("<input disabled><br/>", "tok") is False

    def fail_feed(self, data):
        raise ValueError("parser failure")

    monkeypatch.setattr(activity._RenderedHTMLProbe, "feed", fail_feed)
    assert activity._report_contains_secret("safe text", "tok") is True


def test_report_failure_message_empty_detail_and_exhaustion(monkeypatch):
    token = "TOKEN"
    message = activity._report_failure_message("write report", "", token)
    assert message
    assert token not in message

    monkeypatch.setattr(activity, "_REPORT_FAILURE_VARIANTS", ("{action} TOKEN",))
    assert activity._report_failure_message("write report", "", token) == ""
    sanitized = activity._report_failure_message("write report", "TOKEN detail", token)
    assert token not in sanitized
    assert "*** detail" in sanitized

    from kuper import redaction

    monkeypatch.setattr(redaction, "NAMED_MARKERS", ())
    monkeypatch.setattr(redaction, "PRIVATE_USE_START", 0xE000)
    monkeypatch.setattr(redaction, "PRIVATE_USE_END", 0xE000)
    assert activity._report_failure_message("write report", "TOKEN detail", token) == ""


def _formatted_exception(error):
    return "".join(traceback.format_exception(type(error), error, error.__traceback__))


@pytest.mark.parametrize(
    "failure, cause_name",
    [
        ("template_read_oserror", "OSError"),
        ("template_read_unicode", "UnicodeDecodeError"),
        ("replace_oserror", "OSError"),
        ("temp_oserror", "OSError"),
        ("temp_unicode", "UnicodeEncodeError"),
    ],
)
def test_report_failure_formatted_exception_omits_chained_cause(
    tmp_path, monkeypatch, failure, cause_name
):
    token = "chained-report-token-2509"
    destination = tmp_path / "report.html"
    template_dir = None
    real_open = open

    if failure == "template_read_oserror":

        def failing_open(path, *args, **kwargs):
            if str(path).endswith("template.html"):
                raise OSError(f"template denied for {token}")
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", failing_open)
    elif failure == "template_read_unicode":
        template_dir = tmp_path / "bad-templates"
        template_dir.mkdir()
        (template_dir / "template.html").write_bytes(b"\xff\xfe\x00invalid")
        (template_dir / "commit_template.html").write_text(
            "{{ sha }}", encoding="utf-8"
        )
    elif failure == "replace_oserror":

        def failing_replace(source, target):
            raise OSError(f"replace denied for {token}")

        monkeypatch.setattr(activity.os, "replace", failing_replace)
    elif failure == "temp_oserror":

        def failing_temp(*args, **kwargs):
            raise OSError(f"no temporary file for {token}")

        monkeypatch.setattr(activity.tempfile, "NamedTemporaryFile", failing_temp)
    else:

        def failing_temp_unicode(*args, **kwargs):
            raise UnicodeEncodeError("utf-8", "x", 0, 1, f"bad {token}")

        monkeypatch.setattr(
            activity.tempfile, "NamedTemporaryFile", failing_temp_unicode
        )

    with pytest.raises(KuperReportError) as exc:
        KuperOutput(template_dir=template_dir).generate_report(
            [_commit()], f"Title {token}", str(destination), secret=token
        )

    message = str(exc.value)
    formatted = _formatted_exception(exc.value)
    assert token not in message
    assert token not in formatted
    assert cause_name not in formatted
    assert "The above exception was the direct cause" not in formatted
    assert "During handling of the above exception" not in formatted
    assert not destination.exists()
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []
