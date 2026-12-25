"""Command-line interface for KUPer."""

import argparse
import contextlib
import datetime
import re
import sys
import traceback
from pathlib import Path

from .gitlab_activity import (
    RUNNER,
    STATUS_INCOMPLETE,
    KuperAPIError,
    KuperOutput,
    KuperReportError,
    KuperService,
    is_redactable_secret,
    redact_secret_text,
)
from .gitlab_transport import GitLabTransportError
from .redaction import choose_marker, redact_text

MAX_LOOKBACK_DAYS = 32


class PeriodError(ValueError):
    """Raised when the requested reporting period is invalid."""


def _coerce_date(value):
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        try:
            return datetime.datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except ValueError:
            raise PeriodError("date must be YYYY-MM-DD")
    raise PeriodError("date must be YYYY-MM-DD")


class ReportPeriod:
    """Half-open UTC reporting interval with an optional run-start cutoff."""

    def __init__(self, start_date, end_date, cutoff):
        self.start_date = start_date
        self.end_date = end_date
        self.start_at = datetime.datetime(
            start_date.year,
            start_date.month,
            start_date.day,
            tzinfo=datetime.timezone.utc,
        )
        if end_date is not None:
            day_after = end_date + datetime.timedelta(days=1)
            self.end_at = datetime.datetime(
                day_after.year,
                day_after.month,
                day_after.day,
                tzinfo=datetime.timezone.utc,
            )
            self.cutoff = self.end_at
        else:
            self.end_at = None
            self.cutoff = cutoff

    def contains(self, moment):
        if moment < self.start_at:
            return False
        if self.end_at is not None:
            return moment < self.end_at
        return moment <= self.cutoff

    @property
    def end_label(self):
        if self.end_date is not None:
            return self.end_date.isoformat()
        return self.cutoff.astimezone(datetime.timezone.utc).date().isoformat()


def build_report_period(start_value, end_value=None, now=None):
    """Validate dates and return a ReportPeriod.

    Rejects invalid or reversed ranges and start dates older than 32 UTC
    calendar days before the run date before any GitLab request is made.
    """
    start_date = _coerce_date(start_value)
    end_date = _coerce_date(end_value) if end_value is not None else None
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    now_utc = now.astimezone(datetime.timezone.utc)
    if end_date is not None and end_date < start_date:
        raise PeriodError("end-date must be on or after start-date")
    limit = now_utc.date() - datetime.timedelta(days=MAX_LOOKBACK_DAYS)
    if start_date < limit:
        raise PeriodError(
            f"start-date must be on or after {limit.isoformat()} "
            f"(32 UTC calendar day limit)"
        )
    return ReportPeriod(
        start_date,
        end_date,
        cutoff=None if end_date is not None else now_utc,
    )


def utc_generation_timestamp(now=None):
    """Return the UTC generation timestamp as YYYY-MM-DD HH:MM UTC."""
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    return now.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def safe_filename_component(value):
    """Return a filesystem-safe username component."""
    sanitized = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value)).strip("._-")
    return sanitized or "user"


def _scope_summary(result):
    scope = result.get("scope", {}) or {}
    parts = [f"instance {scope.get('instance', 'unknown')}"]
    parts.append(f"account {scope.get('account', 'unknown')}")
    authors = scope.get("authors")
    if not authors:
        authors = [scope.get("account")] + list(scope.get("aliases") or [])
        authors = [author for author in authors if author]
    if authors:
        parts.append("authors " + ", ".join(authors))
    excludes = scope.get("excludes") or []
    if excludes:
        parts.append("excludes " + ", ".join(excludes))
    projects = scope.get("projects") or []
    if projects:
        parts.append("projects " + ", ".join(projects))
    pairs = scope.get("pairs") or []
    if pairs:
        parts.append("branches " + ", ".join(pairs))
    return "; ".join(parts)


def _period_summary(period_info, period, end_label):
    start = period_info.get("start", period.start_date.isoformat())
    if period_info.get("end_at"):
        return f"{start} to {period_info.get('end', end_label)} (UTC)"
    cutoff = period_info.get("cutoff")
    if cutoff:
        try:
            moment = datetime.datetime.fromisoformat(str(cutoff).replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=datetime.timezone.utc)
            moment = moment.astimezone(datetime.timezone.utc)
            if moment.microsecond:
                cutoff_label = moment.strftime("%Y-%m-%d %H:%M:%S.%f")
            else:
                cutoff_label = moment.strftime("%Y-%m-%d %H:%M:%S")
            return f"{start} 00:00 to {cutoff_label} UTC (run-start cutoff)"
        except ValueError:
            pass
    return f"{start} to {end_label} (UTC)"


def _parse_utc_moment(value):
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        moment = value
    else:
        try:
            moment = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc)


def _format_utc_moment(moment):
    if moment.microsecond:
        return moment.strftime("%Y-%m-%d %H:%M:%S.%f")
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _period_header_dates(period_info, period, end_label):
    info = period_info or {}
    start = info.get("start") or period.start_date.isoformat()
    end = info.get("end") or end_label
    return f"{start} – {end}"


def _period_exact_utc(period_info, period, end_label):
    info = period_info or {}
    start_moment = _parse_utc_moment(info.get("start_at")) or period.start_at
    start = _format_utc_moment(start_moment)
    if info.get("end_at"):
        end_moment = _parse_utc_moment(info.get("end_at")) or period.end_at
        if end_moment is None:
            end_fallback = info.get("end") or end_label
            return f"{start} – {end_fallback} UTC"
        return f"{start} – {_format_utc_moment(end_moment)} UTC"
    cutoff_moment = _parse_utc_moment(info.get("cutoff"))
    if cutoff_moment is None and period.end_at is not None:
        return f"{start} – {_format_utc_moment(period.end_at)} UTC"
    if cutoff_moment is None:
        cutoff_moment = period.cutoff
    if cutoff_moment is not None:
        return f"{start} – {_format_utc_moment(cutoff_moment)} UTC (run start)"
    end = info.get("end") or end_label
    return f"{start} – {end} UTC (run start)"


def _gap_lines(gaps):
    lines = []
    for gap in gaps or []:
        lines.append(
            f"GAP [{gap.get('stage', 'unknown')}] {gap.get('scope', 'unknown')}: "
            f"{gap.get('reason', 'unknown')} - {gap.get('description', '')}"
        )
    return lines


def _advisory_lines(advisories):
    ordered = sorted(
        (item for item in (advisories or []) if isinstance(item, dict)),
        key=lambda item: (
            str(item.get("path_with_namespace", "")),
            str(item.get("branch", "")),
            str(item.get("advisory_type", "")),
        ),
    )
    return [
        f"ADVISORY [{item.get('advisory_type', 'unknown')}] "
        f"{item.get('path_with_namespace', 'unknown')} @ "
        f"{item.get('branch', 'unknown')}: {item.get('occurrence_count', 0)}"
        for item in ordered
    ]


def _detail_summary(detail):
    return {
        "not_requested": "optional diffs not requested",
        "available": "optional diffs available",
        "unavailable": "optional diffs unavailable",
    }.get(detail, str(detail))


_INCOMPLETE_FOOTER = (
    "Report incomplete: required coverage could not be verified; "
    "results above are not a complete report."
)
_SAFE_INCOMPLETE_FOOTERS = (
    "Verification failed: required evidence is missing; output above is partial.",
    "Checks failed: required evidence is missing; output is partial.",
    "STATUS-ALERT: output above is partial.",
)
_STATUS_DISPLAY_FAILURE_VARIANTS = (
    "Error: coverage status cannot be displayed safely without exposing the "
    "configured credential.",
    "Report status withheld to protect the configured credential.",
    "Result status suppressed because its wording collides with the configured "
    "credential.",
    "STATUS WITHHELD",
)


def _safe_cli_message(variants, secret):
    """Return the first wording that contains no eligible secret, else None."""
    if not is_redactable_secret(secret):
        return variants[0] if variants else None
    for message in variants:
        if secret not in message:
            return message
    return None


class _GuardedExit(SystemExit):
    """Numeric exit status carrying only the already-written safe message."""

    def __init__(self, safe_message):
        super().__init__(1)
        self._safe_message = safe_message

    def __str__(self):
        return self._safe_message


def _display_status(status, secret):
    text = str(status)
    if (
        not isinstance(secret, str)
        or not is_redactable_secret(secret)
        or secret not in text
    ):
        return text
    candidates = {
        STATUS_INCOMPLETE: (
            "NOT VERIFIED",
            "GAPS PRESENT",
            "REQUIRES REVIEW",
            "STATUS-ALERT",
        ),
        "complete": (
            "VERIFIED",
            "ALL CHECKS PRESENT",
            "NO GAPS REPORTED",
            "STATUS-OK",
        ),
    }.get(text, ("STATUS-LABEL", "STATUS-ALERT", "STATUS-OK"))
    for candidate in candidates:
        if secret not in candidate:
            return candidate
    return None


def _incomplete_footer(secret):
    if (
        not isinstance(secret, str)
        or not is_redactable_secret(secret)
        or secret not in _INCOMPLETE_FOOTER
    ):
        return _INCOMPLETE_FOOTER
    for candidate in _SAFE_INCOMPLETE_FOOTERS:
        if secret not in candidate:
            return candidate
    return None


def _trailing_secret_prefix(text, secret):
    max_length = min(len(secret) - 1, len(text))
    for length in range(max_length, 0, -1):
        if secret.startswith(text[-length:]):
            return text[-length:]
    return ""


class _StreamRedactionState:
    """Coordinate credential redaction across adjacent stream writes."""

    def __init__(self, secret):
        self._secret = secret
        self._tails = {}
        self._global_tail = ""

    def _record(self, stream, text):
        if not text:
            return
        stream.write(text)
        previous = self._tails.get(stream, "")
        self._tails[stream] = _trailing_secret_prefix(previous + text, self._secret)
        self._global_tail = _trailing_secret_prefix(
            self._global_tail + text, self._secret
        )

    def _tail_contexts(self, stream):
        tails = []
        channel = self._tails.get(stream, "")
        if channel:
            tails.append(channel)
        if self._global_tail and self._global_tail != channel:
            tails.append(self._global_tail)
        return tails

    def _crossing_consume(self, stream, text):
        consume = 0
        for tail in self._tail_contexts(stream):
            combined = tail + text
            start = combined.find(self._secret)
            while start != -1:
                end = start + len(self._secret)
                if start < len(tail) < end:
                    consume = max(consume, end - len(tail))
                start = combined.find(self._secret, start + 1)
        return consume

    def _crossing_marker(self, stream):
        def accepts(marker):
            return all(
                self._secret not in tail + marker
                for tail in self._tail_contexts(stream)
            )

        return choose_marker([self._secret], accepts)

    def write(self, stream, text):
        if not isinstance(text, str):
            return stream.write(text)
        if not text:
            return 0
        remaining = text
        while remaining:
            consume = self._crossing_consume(stream, remaining)
            if not consume:
                break
            marker = self._crossing_marker(stream)
            if marker is not None:
                self._record(stream, marker)
            remaining = remaining[consume:]
        if remaining:
            redacted = redact_text(
                remaining,
                [self._secret],
                accepts=self._remainder_accepts(stream),
            )
            if redacted is not None:
                self._record(stream, redacted)
        return len(text)

    def _remainder_accepts(self, stream):
        def accepts(_marker, proposed):
            return not any(
                self._secret in tail + proposed for tail in self._tail_contexts(stream)
            )

        return accepts

    def finalize(self):
        self._tails.clear()
        self._global_tail = ""

    def close_channel(self, stream):
        self._tails.pop(stream, None)


class _RedactingTextStream:
    """Forward text writes while replacing the configured credential."""

    def __init__(self, stream, secret, state=None):
        self._stream = stream
        self._secret = secret
        self._state = state or _StreamRedactionState(secret)

    def write(self, text):
        if (
            isinstance(text, str)
            and isinstance(self._secret, str)
            and is_redactable_secret(self._secret)
        ):
            return self._state.write(self._stream, text)
        return self._stream.write(text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        return self._stream.flush()

    def close(self):
        self._state.close_channel(self._stream)
        close = getattr(self._stream, "close", None)
        if callable(close):
            return close()
        return None

    def __getattr__(self, name):
        return getattr(self._stream, name)


@contextlib.contextmanager
def _redacted_streams(secret):
    if not is_redactable_secret(secret):
        yield
        return
    original_out = sys.stdout
    original_err = sys.stderr
    state = _StreamRedactionState(secret)
    sys.stdout = _RedactingTextStream(original_out, secret, state)
    sys.stderr = _RedactingTextStream(original_err, secret, state)
    try:
        yield
    finally:
        state.finalize()
        sys.stdout = original_out
        sys.stderr = original_err
        with contextlib.suppress(Exception):
            original_out.flush()
            original_err.flush()


def main():
    """Run the KUPer CLI workflow."""
    service = KuperService()
    output = KuperOutput()

    parser = argparse.ArgumentParser()
    parser.add_argument("--instance", required=True)
    parser.add_argument("--start-date", "-s", required=True)
    parser.add_argument("--end-date", "-e")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()

    try:
        period = build_report_period(args.start_date, args.end_date)
    except PeriodError as error:
        sys.exit(f"Error: {error}")

    config = service.get_config(args.config) if args.config else service.get_config()
    token = config["token"]
    with _redacted_streams(token):
        print(RUNNER)
        try:
            _run(args, service, output, period, config)
        except SystemExit as error:
            if error.code is None or isinstance(error.code, int):
                raise
            message = error.code if isinstance(error.code, str) else str(error.code)
            stored = redact_secret_text(message, token)
            if stored:
                text = stored if stored.endswith("\n") else stored + "\n"
                sys.stderr.write(text)
            raise _GuardedExit(stored) from None
        except Exception:  # pragma: no cover - exercised by subprocess test
            sys.stderr.write(traceback.format_exc())
            sys.exit(1)


def _run(args, service, output, period, config):
    token = config["token"]
    excludes = config.get("excludes", [])
    aliases = config.get("author_emails", [])
    instance = args.instance.rstrip("/")

    transport = service.create_transport(instance, token)
    user = service.get_current_user(instance, token, transport=transport)
    if not user:
        sys.exit("Error: Could not fetch user profile")
    if not isinstance(user, dict) or not all(
        isinstance(user.get(field), str) and user[field].strip()
        for field in ("email", "username")
    ):
        sys.exit("Error: GitLab user profile is missing a valid email and username")

    end_label = period.end_label
    print(
        f"Fetching commits for {user['email']} from "
        f"{period.start_date.isoformat()} to {end_label}..."
    )
    try:
        result = service.get_gitlab_commits(
            instance,
            token,
            period.start_date,
            user["email"],
            excludes,
            args.report,
            end_date=period.end_date,
            aliases=aliases,
            transport=transport,
            period=period,
        )
    except (KuperAPIError, GitLabTransportError, PeriodError) as error:
        sys.exit(f"Error: {error}")

    if not isinstance(result, dict):
        result = {}
    commits = result.get("commits", [])
    gaps = result.get("gaps", [])
    advisories = result.get("advisories", [])
    advisory_lines = _advisory_lines(advisories)
    status = result.get("status", "incomplete")
    period_info = result.get("period", {}) or {}
    display_period = _period_summary(period_info, period, end_label)
    scope_summary = _scope_summary(result)
    display_status = _display_status(status, token)
    incomplete_footer = (
        _incomplete_footer(token) if status == STATUS_INCOMPLETE else None
    )
    if display_status is None or (
        status == STATUS_INCOMPLETE and incomplete_footer is None
    ):
        message = _safe_cli_message(_STATUS_DISPLAY_FAILURE_VARIANTS, token)
        if message is None:
            sys.exit(1)
        sys.exit(message)
    print(f"Report period: {display_period}")
    print(f"Report scope: {scope_summary}")
    print(f"Coverage status: {display_status}")
    for line in _gap_lines(gaps):
        print(line)
    if advisory_lines:
        print("Advisories:")
        for line in advisory_lines:
            print(f"  {line}")

    if commits:
        output.print_console_output(commits, args.report)
    elif status != STATUS_INCOMPLETE:
        print("No qualifying commits found within the verified scope.")

    if args.report:
        now = datetime.datetime.now()
        safe_username = safe_filename_component(
            redact_secret_text(user["username"], token)
        )
        fname = (
            f"commit_report_{safe_username}_{now.strftime('%Y-%m-%d_%H-%M-%S')}.html"
        )
        report_title = (
            f"Commit Report for {user['email']} - Period: "
            f"{period_info.get('start', period.start_date.isoformat())} to "
            f"{period_info.get('end', end_label)}"
        )
        verified_zero = (
            "No qualifying commits found within the verified scope."
            if not commits and status != STATUS_INCOMPLETE
            else ""
        )
        scope = result.get("scope", {}) or {}
        report_meta = {
            "report_status": display_status,
            "report_status_class": ("alert" if status == STATUS_INCOMPLETE else "ok"),
            "report_period": _period_header_dates(period_info, period, end_label),
            "report_period_exact": _period_exact_utc(period_info, period, end_label),
            "report_generated": utc_generation_timestamp(),
            "report_account": scope.get("account") or user["email"],
            "report_instance": scope.get("instance") or instance,
            "report_detail": _detail_summary(result.get("detail")),
            "report_zero": verified_zero,
            "report_gaps": "\n".join(_gap_lines(gaps)),
            "report_advisory_lines": "\n".join(advisory_lines),
        }
        try:
            report_path = output.generate_report(
                commits,
                report_title,
                fname,
                report_meta=report_meta,
                secret=token,
            )
        except KuperReportError as error:
            detail = str(error)
            if not detail:
                sys.exit(1)
            sys.exit(f"Error: {detail}")
        print(f"\nReport generated: {redact_secret_text(report_path, token)}")

    if status == STATUS_INCOMPLETE:
        print(incomplete_footer)
        sys.exit(1)


if __name__ == "__main__":
    main()
