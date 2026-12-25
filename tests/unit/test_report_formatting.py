"""Unit regressions for redesigned report period and generation formatting."""

import datetime

from kuper import cli as kuper_cli


def _at(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def _period_info(period):
    cutoff = period.end_at if period.end_at is not None else period.cutoff
    return {
        "start": period.start_date.isoformat(),
        "end": period.end_label,
        "start_at": period.start_at.isoformat(),
        "end_at": (period.end_at.isoformat() if period.end_at is not None else None),
        "cutoff": cutoff.isoformat(),
    }


def test_period_header_dates_explicit_end_uses_iso_range():
    period = kuper_cli.build_report_period(
        "2026-03-16", "2026-04-15", now=_at("2026-04-16T08:00:00Z")
    )
    info = _period_info(period)

    assert (
        kuper_cli._period_header_dates(info, period, period.end_label)
        == "2026-03-16 – 2026-04-15"
    )


def test_period_header_dates_omitted_end_uses_effective_inclusive_end_date():
    period = kuper_cli.build_report_period(
        "2026-12-22", None, now=_at("2026-12-22T11:15:30Z")
    )
    info = _period_info(period)

    assert period.end_label == "2026-12-22"
    assert (
        kuper_cli._period_header_dates(info, period, period.end_label)
        == "2026-12-22 – 2026-12-22"
    )

    crossing = kuper_cli.build_report_period(
        "2026-12-22", None, now=_at("2026-12-23T00:30:00Z")
    )
    crossing_info = _period_info(crossing)
    assert (
        kuper_cli._period_header_dates(crossing_info, crossing, crossing.end_label)
        == "2026-12-22 – 2026-12-23"
    )


def test_period_exact_utc_explicit_end_boundaries():
    period = kuper_cli.build_report_period(
        "2026-03-16", "2026-04-15", now=_at("2026-04-16T08:00:00Z")
    )
    info = _period_info(period)

    assert (
        kuper_cli._period_exact_utc(info, period, period.end_label)
        == "2026-03-16 00:00:00 – 2026-04-16 00:00:00 UTC"
    )


def test_period_exact_utc_omitted_end_uses_run_start_without_cutoff_tokens():
    period = kuper_cli.build_report_period(
        "2026-12-22", None, now=_at("2026-12-22T11:15:30Z")
    )
    info = _period_info(period)

    exact = kuper_cli._period_exact_utc(info, period, period.end_label)

    assert exact == "2026-12-22 00:00:00 – 2026-12-22 11:15:30 UTC (run start)"
    assert "cut-off" not in exact
    assert "cutoff" not in exact.lower()

    fractional = kuper_cli.build_report_period(
        "2026-12-22", None, now=_at("2026-12-22T11:15:30.123456Z")
    )
    fractional_info = _period_info(fractional)
    assert (
        kuper_cli._period_exact_utc(fractional_info, fractional, fractional.end_label)
        == "2026-12-22 00:00:00 – 2026-12-22 11:15:30.123456 UTC (run start)"
    )


def test_utc_generation_timestamp_is_utc_minute_precision():
    assert (
        kuper_cli.utc_generation_timestamp(_at("2026-12-25T18:45:59+00:00"))
        == "2026-12-25 18:45 UTC"
    )
    assert (
        kuper_cli.utc_generation_timestamp(_at("2026-12-25T23:45:00-05:00"))
        == "2026-12-26 04:45 UTC"
    )
    assert (
        kuper_cli.utc_generation_timestamp(datetime.datetime(2026, 12, 25, 18, 45))
        == "2026-12-25 18:45 UTC"
    )


def test_generation_timestamp_is_independent_of_omitted_end_boundary_across_midnight():
    period = kuper_cli.build_report_period(
        "2026-12-22", None, now=_at("2026-12-22T23:59:59Z")
    )
    info = _period_info(period)

    exact = kuper_cli._period_exact_utc(info, period, period.end_label)
    generated = kuper_cli.utc_generation_timestamp(_at("2026-12-23T00:05:10Z"))

    assert exact == "2026-12-22 00:00:00 – 2026-12-22 23:59:59 UTC (run start)"
    assert generated == "2026-12-23 00:05 UTC"
    assert generated.split()[0] != period.end_label
