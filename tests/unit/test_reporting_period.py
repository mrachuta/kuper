import datetime

import pytest

from kuper import cli as kuper_cli

UTC = datetime.timezone.utc


def at(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def test_explicit_period_uses_half_open_utc_bounds():
    period = kuper_cli.build_report_period(
        "2026-12-20", "2026-12-21", now=at("2026-12-22T12:00:00Z")
    )
    assert period.start_at == at("2026-12-20T00:00:00Z")
    assert period.end_at == at("2026-12-22T00:00:00Z")
    assert period.contains(at("2026-12-20T00:00:00Z"))
    assert period.contains(at("2026-12-21T23:59:59.999999Z"))
    assert not period.contains(at("2026-12-19T23:59:59Z"))
    assert not period.contains(at("2026-12-22T00:00:00Z"))
    assert period.end_label == "2026-12-21"


def test_same_day_range_is_valid_and_covers_whole_day():
    period = kuper_cli.build_report_period(
        "2026-12-22", "2026-12-22", now=at("2026-12-22T12:00:00Z")
    )
    assert period.contains(at("2026-12-22T00:00:00Z"))
    assert period.contains(at("2026-12-22T23:59:59Z"))
    assert not period.contains(at("2026-12-23T00:00:00Z"))


def test_omitted_end_uses_run_start_cutoff():
    cutoff = at("2026-12-22T11:15:30Z")
    period = kuper_cli.build_report_period("2026-12-22", None, now=cutoff)
    assert period.contains(at("2026-12-22T11:15:30Z"))
    assert not period.contains(at("2026-12-22T11:15:30.000001Z"))
    assert period.end_label == "2026-12-22"


def test_invalid_and_reversed_dates_are_rejected():
    with pytest.raises(kuper_cli.PeriodError, match="date must be YYYY-MM-DD"):
        kuper_cli.build_report_period("2026/12/22", now=at("2026-12-22T12:00:00Z"))
    with pytest.raises(
        kuper_cli.PeriodError, match="end-date must be on or after start-date"
    ):
        kuper_cli.build_report_period(
            "2026-12-22", "2026-12-21", now=at("2026-12-22T12:00:00Z")
        )


def test_day_32_is_accepted_and_day_33_is_rejected_with_limit_reason():
    now = at("2026-12-22T12:00:00Z")
    accepted = kuper_cli.build_report_period("2026-11-20", now=now)
    assert accepted.start_date == datetime.date(2026, 11, 20)
    with pytest.raises(kuper_cli.PeriodError, match="32 UTC calendar day limit") as exc:
        kuper_cli.build_report_period("2026-11-19", now=now)
    assert "on or after 2026-11-20" in str(exc.value)


@pytest.mark.parametrize(
    "argv",
    [
        ["kuper", "--instance", "https://gitlab.example", "--start-date", "not-a-date"],
        [
            "kuper",
            "--instance",
            "https://gitlab.example",
            "--start-date",
            "2026-12-22",
            "--end-date",
            "2026-12-21",
        ],
        [
            "kuper",
            "--instance",
            "https://gitlab.example",
            "--start-date",
            "2020-01-01",
        ],
    ],
)
def test_rejected_input_makes_no_gitlab_requests_or_config_reads(
    monkeypatch, argv, capsys
):
    def fail(*args, **kwargs):
        raise AssertionError("rejected input must not touch config or GitLab")

    monkeypatch.setattr(kuper_cli.sys, "argv", argv)
    monkeypatch.setattr(kuper_cli.KuperService, "get_config", fail)
    monkeypatch.setattr(kuper_cli.KuperService, "create_transport", fail)
    monkeypatch.setattr(kuper_cli.KuperService, "get_current_user", fail)

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert str(exc.value).startswith("Error: ")
    capsys.readouterr()
