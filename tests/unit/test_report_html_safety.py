"""Unit regressions for HTML report field rendering and publication safety."""

import traceback
from html.parser import HTMLParser
from pathlib import Path

import pytest
from support import patch_redaction_markers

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
        "report_period_exact": f"period exact {token}",
        "report_instance": f"instance {token}",
        "report_account": f"account {token}",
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


def test_report_scope_slot_is_no_longer_consumed(tmp_path):
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "{{ report_scope }}|{{ report_account }}</body></html>",
    )
    token = "scope-drop-token-2601"

    report = KuperOutput(template_dir=templates).generate_report(
        [],
        "Scope drop",
        str(tmp_path / "scope.html"),
        report_meta={
            "report_scope": f"leaked {token}",
            "report_account": "dev@example.com",
        },
        secret=token,
    )
    source = report.read_text(encoding="utf-8")

    assert "{{ report_scope }}" in source
    assert "leaked" not in source
    assert token not in source
    assert "dev@example.com" in source


def test_renderer_metadata_defaults_are_empty_strings(tmp_path):
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "{{ report_status }}|{{ report_period }}|{{ report_period_exact }}|"
        "{{ report_generated }}|{{ report_account }}|{{ report_instance }}|"
        "{{ report_detail }}|{{ report_zero }}</body></html>",
    )

    report = KuperOutput(template_dir=templates).generate_report(
        [],
        "Defaults report",
        str(tmp_path / "defaults.html"),
        secret="dummy-default-token-2602",
    )
    source = report.read_text(encoding="utf-8")

    assert "{{" not in source and "}}" not in source
    assert "|||||||" in source
    assert "Coverage status:" not in source


def test_raw_html_slots_are_renderer_built_and_not_overridable(tmp_path):
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "{{ commits }}{{ report_controls }}{{ report_gaps_alert }}"
        "{{ report_advisories }}{{ unknown_slot }}</body></html>",
        commit_template="<article>{{ sha }} {{ commit_message }}</article>",
    )
    token = "raw-slot-token-2603"
    commit = _commit(message=f"safe {token} <b>x</b>", short_sha="sha-1")
    meta = {
        key: f"injected {token}"
        for key in (
            "commits",
            "report_controls",
            "report_gaps_alert",
            "report_advisories",
        )
    }
    meta.update(
        {
            "report_status": f"status {token}",
            "report_status_class": "alert",
            "report_gaps": (f"GAP [stage] scope: reason - <b>{token}</b>"),
        }
    )

    report = KuperOutput(template_dir=templates).generate_report(
        [commit],
        f"Raw slots {token}",
        str(tmp_path / "raw.html"),
        report_meta=meta,
        secret=token,
    )
    source = report.read_text(encoding="utf-8")

    assert token not in source
    assert "injected" not in source
    assert "<article>sha-1 safe *** &lt;b&gt;x&lt;/b&gt;</article>" in source
    assert "<b>" not in source
    assert "&lt;b&gt;" in source
    assert 'id="expand-all"' in source
    assert ">Expand all<" in source
    assert ">Collapse all<" in source
    assert "{{ unknown_slot }}" in source
    assert "coverage-alert" in source
    assert 'class="advisory-section"' not in source
    assert "GAP [stage] scope: reason - &lt;b&gt;***&lt;/b&gt;" in source


def test_raw_html_slots_default_empty_for_direct_renderer_callers(tmp_path):
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "<div id='commits'>{{ commits }}</div>"
        "<div id='controls'>{{ report_controls }}</div>"
        "<div id='alert'>{{ report_gaps_alert }}</div>"
        "</body></html>",
    )

    report = KuperOutput(template_dir=templates).generate_report(
        [], "Empty defaults", str(tmp_path / "empty.html"), secret="token-2604"
    )
    source = report.read_text(encoding="utf-8")

    assert "{{" not in source
    assert "<button" not in source
    assert "coverage-alert" not in source


def test_packaged_report_commit_controls_and_collapsed_details(tmp_path):
    commits = [
        _commit(
            repo_name="team/one",
            short_sha="same1234",
            message="First <b>subject</b>",
            url="https://gitlab.example/team/one/-/commit/1",
            detail="available",
            diff="+added line",
        ),
        _commit(
            repo_name="team/two",
            short_sha="same1234",
            message="Second subject",
            url="https://gitlab.example/team/two/-/commit/2",
            detail="unavailable",
            diff="",
        ),
    ]

    report = KuperOutput().generate_report(
        commits,
        "Commit controls",
        str(tmp_path / "controls.html"),
        secret="ctrl-token-2801",
    )
    source = report.read_text(encoding="utf-8")

    assert source.count("<h2>team/one</h2>") == 1
    assert source.count("<h2>team/two</h2>") == 1
    assert source.count('<details class="commit-details">') == 2
    assert "<details open" not in source
    assert source.count("<summary>Details and Diff</summary>") == 2
    assert 'class="controls"' in source
    assert 'id="expand-all"' in source and 'id="collapse-all"' in source
    assert 'type="button">Expand all<' in source
    assert 'type="button">Collapse all<' in source
    assert source.count("same1234") == 2
    assert "First &lt;b&gt;subject&lt;/b&gt;" in source
    assert "<b>subject</b>" not in source
    assert (
        "<strong>Optional detail:</strong> Optional diff available in details."
        in source
    )
    assert (
        "<strong>Optional detail:</strong> Optional diff unavailable for this "
        "commit." in source
    )
    assert "+added line" in source


def test_packaged_template_zero_entries_has_no_controls_and_no_external_assets(
    tmp_path,
):
    templates = Path(activity.__file__).resolve().parent / "templates"
    template_source = (templates / "template.html").read_text(encoding="utf-8")
    assert "<link" not in template_source
    assert "<script src" not in template_source
    assert "@import" not in template_source
    assert "url(http" not in template_source
    assert "<img" not in template_source

    report = KuperOutput().generate_report(
        [],
        "Empty controls",
        str(tmp_path / "emptycontrols.html"),
        secret="empty-token-2802",
    )
    source = report.read_text(encoding="utf-8")

    assert "<h1>Empty controls</h1>" in source
    assert 'class="report-notice"' in source
    assert "Coverage status:</strong>" in source
    assert "<button" not in source
    assert 'class="controls"' not in source
    assert "<details" not in source
    assert "if (expandAll && collapseAll)" in source


def test_gaps_alert_only_built_for_incomplete_status_and_escaped(tmp_path):
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "{{ report_gaps_alert }}{{ commits }}</body></html>",
        commit_template="<article>{{ sha }}</article>",
    )
    token = "alert-gap-token-2701"
    gap_text = f"GAP [stage] scope: reason - <b>{token}</b>"

    complete = KuperOutput(template_dir=templates).generate_report(
        [],
        f"Complete {token}",
        str(tmp_path / "complete-alert.html"),
        report_meta={
            "report_status": "complete",
            "report_gaps": gap_text,
            "report_period": "2026-12-22 – 2026-12-22",
        },
        secret=token,
    )
    complete_source = complete.read_text(encoding="utf-8")
    assert "coverage-alert" not in complete_source
    assert "Coverage gaps" not in complete_source
    assert "GAP [" not in complete_source
    assert token not in complete_source

    incomplete = KuperOutput(template_dir=templates).generate_report(
        [],
        f"Incomplete {token}",
        str(tmp_path / "incomplete-alert.html"),
        report_meta={
            "report_status": "incomplete",
            "report_gaps": gap_text,
        },
        secret=token,
    )
    incomplete_source = incomplete.read_text(encoding="utf-8")
    assert "coverage-alert" in incomplete_source
    assert "Coverage gaps:" in incomplete_source
    assert token not in incomplete_source
    assert "<b>" not in incomplete_source
    assert "GAP [stage] scope: reason - &lt;b&gt;***&lt;/b&gt;" in incomplete_source


def test_packaged_template_footer_and_absence_of_scope_and_cutoff_tokens(tmp_path):
    templates = Path(activity.__file__).resolve().parent / "templates"
    template_source = (templates / "template.html").read_text(encoding="utf-8")
    commit_source = (templates / "commit_template.html").read_text(encoding="utf-8")
    for source in (template_source, commit_source):
        assert "report_scope" not in source
        assert "Scope:" not in source
        assert "cut-off" not in source.lower()
        assert "cutoff" not in source.lower()

    report = KuperOutput().generate_report(
        [_commit()],
        "Footer report",
        str(tmp_path / "footer.html"),
        report_meta={
            "report_status": "complete",
            "report_period": "2026-12-22 – 2026-12-22",
            "report_period_exact": ("2026-12-22 00:00:00 – 2026-12-23 00:00:00 UTC"),
            "report_instance": "https://gitlab.example",
            "report_account": "dev@example.com",
            "report_detail": "optional diffs not requested",
        },
        secret="footer-token-2902",
    )
    source = report.read_text(encoding="utf-8")

    footer = source.split('<footer class="tech-footer">', 1)[1].split("</footer>", 1)[0]
    assert (
        "<strong>Period (UTC):</strong> "
        "2026-12-22 00:00:00 – 2026-12-23 00:00:00 UTC" in footer
    )
    assert "<strong>Instance:</strong> https://gitlab.example" in footer
    assert "<strong>Account:</strong> dev@example.com" in footer
    assert "<strong>Optional details:</strong> optional diffs not requested" in footer
    assert "cut-off" not in source.lower()
    assert "cutoff" not in source.lower()
    assert "Scope:" not in source
    assert ".tech-footer" in source
    assert "font-size: .78rem" in source
    assert "color: #57606a" in source


def test_credential_assembled_only_after_escaping_is_refused(tmp_path):
    token = "a&b"
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "<p>{{ report_account }}&amp;{{ report_status }}</p></body></html>",
    )
    destination = tmp_path / "assembled.html"

    with pytest.raises(KuperReportError) as exc:
        KuperOutput(template_dir=templates).generate_report(
            [],
            "Title",
            str(destination),
            report_meta={"report_account": "a", "report_status": "b"},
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

    patch_redaction_markers(monkeypatch)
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


# --- Legacy report rendering contracts (moved from test_kuper_unit) ---


def test_generate_report_creates_html(tmp_path, monkeypatch):
    templates = tmp_path / "templates"
    templates.mkdir()
    output = KuperOutput(template_dir=templates)
    (templates / "template.html").write_text(
        "<html><body><h1>{{ report_title }}</h1>{{ commits }}</body></html>",
        encoding="utf-8",
    )
    (templates / "commit_template.html").write_text(
        "<article>{{ sha }} {{ branch }} {{ date }} {{ commit_message }} {{ diff }}</article>",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    generated_path = output.generate_report(
        commits=[
            {
                "repo_name": "team/repo-a",
                "url": "https://example/commit/1",
                "message": "Initial commit\nextra details",
                "diff": "",
                "short_sha": "abc12345",
                "branch": "main",
                "date": "2026-04-19 10:00",
            },
            {
                "repo_name": "team/repo-b",
                "url": "https://example/commit/2",
                "message": "Second commit",
                "diff": "diff --git a b",
                "short_sha": "def67890",
                "branch": "feature/x",
                "date": "2026-04-19 10:15",
            },
        ],
        report_title="Unit Test Report",
        output_filename="report.html",
    )

    report = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert generated_path == tmp_path / "report.html"
    assert "Unit Test Report" in report
    assert "<h2>team/repo-a</h2>" in report
    assert "<h2>team/repo-b</h2>" in report
    assert "Initial commit" in report
    assert "Diff not available." in report
    assert "diff --git a b" in report


def test_render_report_preserves_literal_polish_markup_and_slot_like_text(
    tmp_path,
):
    output = KuperOutput()
    message = "Zażółć gęślą jaźń <b>markup</b> {{ report_status }} {{ sha }}"
    diff = "+literal {{ report_title }} <script>alert(1)</script>"
    commit = {
        "sha": "a" * 40,
        "repo_name": "team/repo",
        "date": "2026-12-22 10:00",
        "branch": "main",
        "short_sha": "abc12345",
        "url": "https://example/commit/1",
        "message": message,
        "diff": diff,
        "detail": "available",
    }
    report_path = tmp_path / "report.html"

    output.generate_report(
        [commit],
        "Literal <report>",
        str(report_path),
        report_meta={
            "report_status": "complete",
            "report_period": "2026-12-22 – 2026-12-22",
            "report_period_exact": ("2026-12-22 00:00:00 – 2026-12-23 00:00:00 UTC"),
            "report_instance": "https://gitlab.com",
            "report_account": "dev@example.com",
            "report_gaps": "",
            "report_detail": "optional diffs available",
        },
    )

    report = report_path.read_text(encoding="utf-8")
    assert "Zażółć gęślą jaźń" in report
    assert "&lt;b&gt;markup&lt;/b&gt;" in report
    assert "<b>markup</b>" not in report
    assert "{{ report_status }}" in report
    assert "{{ sha }}" in report
    assert "{{ report_title }}" in report
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in report
    assert "<script>alert(1)</script>" not in report
    assert "Coverage status:</strong> complete" in report


def test_generate_report_default_templates_do_not_depend_on_working_directory(
    tmp_path, monkeypatch
):
    output = KuperOutput()
    monkeypatch.chdir(tmp_path)
    report_path = tmp_path / "report.html"

    output.generate_report(
        [
            {
                "repo_name": "team/repo",
                "url": "https://example/commit/1",
                "message": "message",
                "diff": "",
                "short_sha": "abc12345",
                "branch": "main",
                "date": "2026-04-19 10:00",
            }
        ],
        "Report",
        report_path,
        report_meta={
            "report_status": "complete",
            "report_period": "2026-04-19 – 2026-04-19",
            "report_period_exact": ("2026-04-19 00:00:00 – 2026-04-20 00:00:00 UTC"),
            "report_instance": "https://example",
            "report_account": "dev@example.com",
            "report_gaps": "",
            "report_detail": "optional diffs not requested",
        },
    )

    report = report_path.read_text(encoding="utf-8")
    assert "Coverage status:</strong> complete" in report
    assert "Period:</strong> 2026-04-19 – 2026-04-19" in report
    assert "2026-04-19 00:00:00 – 2026-04-20 00:00:00 UTC" in report
    assert "Scope:" not in report
    assert "Diff omitted (report not requested)." in report
    assert "{{" not in report


def test_print_console_output_for_list_and_diff_modes(capsys):
    renderer = KuperOutput()
    commits = [
        {
            "repo_name": "team/repo",
            "date": "2026-04-19 10:00",
            "branch": "main",
            "short_sha": "abc12345",
            "url": "https://example/commit/1",
            "message": "Commit title\nDetails",
            "diff": "",
        }
    ]

    renderer.print_console_output(commits, fetch_diffs=False)
    rendered_output = capsys.readouterr().out
    assert "===> REPOSITORY: team/repo" in rendered_output
    assert "abc12345" in rendered_output
    assert "'Commit title'" in rendered_output

    renderer.print_console_output(commits, fetch_diffs=True)
    rendered_output = capsys.readouterr().out
    assert "https://example/commit/1" in rendered_output


def test_advisory_section_is_renderer_built_redacted_escaped_and_empty_omitted(
    tmp_path,
):
    token = "advisory-report-token-2705"
    templates = _templates(
        tmp_path,
        "<html><body><h1>{{ report_title }}</h1>"
        "{{ report_advisories }}{{ commits }}</body></html>",
        commit_template="<article>{{ sha }}</article>",
    )
    lines = (
        f"ADVISORY [history_rewrite] team/<b>{token}</b> @ main: 2\n"
        "ADVISORY [rewritten_third_party_commits] team/repo @ feature: 1"
    )
    report = KuperOutput(template_dir=templates).generate_report(
        [],
        f"Advisories {token}",
        str(tmp_path / "advisory.html"),
        report_meta={
            "report_status": "complete",
            "report_advisories": f"injected {token} <b>raw</b>",
            "report_advisory_lines": lines,
        },
        secret=token,
    )
    source = report.read_text(encoding="utf-8")
    rendered_text = "".join(render(source).text_parts)

    assert "injected" not in source
    assert token not in source
    assert token not in rendered_text
    assert "<b>" not in source
    assert 'class="advisory-section"' in source
    assert "<h2>Advisories</h2>" in source
    assert "ADVISORY [history_rewrite] team/&lt;b&gt;***&lt;/b&gt; @ main: 2" in source
    assert (
        "ADVISORY [rewritten_third_party_commits] team/repo @ feature: 1"
        in rendered_text
    )
    assert "coverage-alert" not in source

    empty = KuperOutput(template_dir=templates).generate_report(
        [],
        "Empty Advisory Section",
        str(tmp_path / "advisory-empty.html"),
        report_meta={"report_status": "complete"},
        secret=token,
    )
    empty_source = empty.read_text(encoding="utf-8")
    assert 'class="advisory-section"' not in empty_source
    assert "<h2>Advisories</h2>" not in empty_source
    assert "{{" not in empty_source


def test_packaged_template_advisory_section_is_distinct_and_omitted_empty(tmp_path):
    source_template = (
        Path(activity.__file__).resolve().parent / "templates" / "template.html"
    ).read_text(encoding="utf-8")
    assert "{{ report_advisories }}" in source_template
    assert ".advisory-section" in source_template
    assert "coverage-alert" in source_template

    report = KuperOutput().generate_report(
        [],
        "Packaged Advisory",
        str(tmp_path / "packaged-advisory.html"),
        report_meta={
            "report_status": "complete",
            "report_advisory_lines": ("ADVISORY [history_rewrite] team/repo @ main: 2"),
        },
        secret="packaged-advisory-token-2706",
    )
    source = report.read_text(encoding="utf-8")
    section = source.split('<section class="advisory-section"', 1)[1]
    assert "Advisories" in section
    assert "ADVISORY [history_rewrite] team/repo @ main: 2" in source
    empty = KuperOutput().generate_report(
        [],
        "Empty Packaged Advisory",
        str(tmp_path / "packaged-advisory-empty.html"),
        report_meta={"report_status": "complete"},
        secret="packaged-advisory-token-2706",
    )
    assert 'class="advisory-section"' not in empty.read_text(encoding="utf-8")


def test_new_dedup_advisories_are_redacted_escaped_and_structure_preserved(tmp_path):
    token = "dedup-advisory-token-3101"
    lines = (
        "ADVISORY [duplicate_content_merged] team/<b>repo</b> @ feature/żółć: 2 "
        f"{token}\n"
        "ADVISORY [non_comparable_diff] team/alpha @ main: 1"
    )
    report_path = KuperOutput().generate_report(
        [],
        "New dedup advisories",
        str(tmp_path / "dedup-advisory.html"),
        report_meta={
            "report_status": "complete",
            "report_status_class": "ok",
            "report_advisory_lines": lines,
            "report_advisories": f"injected {token} <b>raw</b>",
        },
        secret=token,
    )
    source = report_path.read_text(encoding="utf-8")
    assert token not in source
    assert "injected" not in source
    assert 'class="advisory-section"' in source
    assert "<h2>Advisories</h2>" in source
    section = source.split('<section class="advisory-section"', 1)[1]
    assert "team/&lt;b&gt;repo&lt;/b&gt;" in section
    assert "feature/żółć" in section
    assert "ADVISORY [duplicate_content_merged]" in section
    assert "ADVISORY [non_comparable_diff]" in section
    assert section.index("duplicate_content_merged") < section.index(
        "non_comparable_diff"
    )
    assert 'class="coverage-alert"' not in source
    empty_path = KuperOutput().generate_report(
        [],
        "No advisories",
        str(tmp_path / "no-advisory.html"),
        report_meta={"report_status": "complete", "report_advisory_lines": ""},
        secret=token,
    )
    empty_source = empty_path.read_text(encoding="utf-8")
    assert 'class="advisory-section"' not in empty_source
    assert "ADVISORY [" not in empty_source
