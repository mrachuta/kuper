#!/usr/bin/env python3

import codecs
import datetime
import html
import os
import re
import sys
import tempfile
import time
import urllib.parse
import warnings
from html.parser import HTMLParser
from pathlib import Path
from typing import NoReturn

import yaml

from .content_dedup import InvalidDiffPayload, classify_diff_payload
from .gitlab_transport import (
    GitLabTransport,
    GitLabTransportError,
)
from .redaction import is_redactable_secret, ordered_secrets, redact_text

RUNNER = r"""
⠀⠀⠀⠀⠀⠀⠀⢀⣀⣀⡀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⠀⠀⢀⣴⣿⣿⣿⣿⣿⣿⣦⡀⠀⠀⠀⠀⠀⣀⡀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⠀⣰⣿⣿⠸⢿⣿⣿⣿⣿⣿⣿⣦⡀⠀⠰⠯⠟⠛⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⢰⣿⡏⣴⢸⣶⣼⣿⣿⣿⡿⠿⠿⣷⡄⢿⣟⣖⠒⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⣿⣿⣿⣶⢠⣬⢹⣿⡿⠋⣠⣶⣦⣈⠻⣦⠈⠋⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⢻⣿⣈⠻⠸⢋⣼⡿⠁⣼⡿⠻⣿⣿⣷⣄⣠⣴⠆⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⠀⠻⣿⣿⢸⣿⡟⠀⢸⣿⣿⣦⣄⡉⠛⠛⠛⠋⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⠀⠀⠈⠛⠿⠋⠀⠀⢻⣿⣿⣿⣿⣿⣧⡀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⣀⣀⣤⣶⣄⠀⠀⠈⠿⢿⣿⣿⣿⣿⣿⣶⣤⡀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠸⠟⠛⠉⠻⣿⣧⡀⣼⣶⣤⣄⠉⠉⠛⠛⠻⢿⣿⣦⡀⠀⠀⠀⣠⡀⠀⠀
⠀⠀⠀⠀⠀⠀⠀⠙⢿⣿⣿⡿⠋⠁⠀⠀     ⠀⠙⢿⣿⣆⣠⣾⠟⠁⠀⠀
⠀⠀⠀⠀⠀⠀⠀⠀⠀⠈⠁⠀⠀⠀⠀⠀⠀⠀        ⠻⣿⡿⠁⠀⠀⠀⠀
KUPer :: run for your commmits :: (c) 2026
"""

ZERO_SHA = "0" * 40
DETAIL_NOT_REQUESTED = "not_requested"
DETAIL_AVAILABLE = "available"
DETAIL_UNAVAILABLE = "unavailable"
STATUS_COMPLETE = "complete"
STATUS_INCOMPLETE = "incomplete"
RANGE_CAPABILITY_UNCHECKED = "unchecked"
RANGE_CAPABILITY_SUPPORTED = "supported"
RANGE_CAPABILITY_UNSUPPORTED = "unsupported"
RANGE_CAPABILITY_UNAVAILABLE = "unavailable"


class KuperAPIError(RuntimeError):
    """Raised when GitLab data collection cannot produce a complete result."""


class KuperReportError(RuntimeError):
    """Raised when an HTML report cannot be generated safely."""


class _AdvisoryLedger:
    """Aggregate non-fatal advisory notices without touching coverage gaps."""

    def __init__(self):
        self._history_rewrites = {}
        self._third_party_commits = {}
        self._content_duplicates = {}
        self._non_comparable_commits = {}

    def record_history_rewrite(self, path_with_namespace, branch):
        key = ("history_rewrite", str(path_with_namespace), str(branch))
        self._history_rewrites[key] = self._history_rewrites.get(key, 0) + 1

    def record_third_party_commit(self, path_with_namespace, branch, sha):
        key = (str(path_with_namespace), str(branch))
        self._third_party_commits.setdefault(key, set()).add(str(sha).lower())

    def record_content_duplicate(self, path_with_namespace, branch, count):
        if count <= 0:
            return
        key = (str(path_with_namespace), str(branch))
        self._content_duplicates[key] = self._content_duplicates.get(key, 0) + int(
            count
        )

    def record_non_comparable_commit(self, path_with_namespace, branch, sha):
        key = (str(path_with_namespace), str(branch))
        self._non_comparable_commits.setdefault(key, set()).add(str(sha).lower())

    def records(self):
        records = []
        for (advisory_type, path, branch), count in self._history_rewrites.items():
            records.append(
                {
                    "advisory_type": advisory_type,
                    "path_with_namespace": path,
                    "branch": branch,
                    "occurrence_count": count,
                }
            )
        for (path, branch), shas in self._third_party_commits.items():
            if not shas:
                continue
            records.append(
                {
                    "advisory_type": "rewritten_third_party_commits",
                    "path_with_namespace": path,
                    "branch": branch,
                    "occurrence_count": len(shas),
                }
            )
        for (path, branch), count in self._content_duplicates.items():
            if count <= 0:
                continue
            records.append(
                {
                    "advisory_type": "duplicate_content_merged",
                    "path_with_namespace": path,
                    "branch": branch,
                    "occurrence_count": count,
                }
            )
        for (path, branch), shas in self._non_comparable_commits.items():
            if not shas:
                continue
            records.append(
                {
                    "advisory_type": "non_comparable_diff",
                    "path_with_namespace": path,
                    "branch": branch,
                    "occurrence_count": len(shas),
                }
            )
        records.sort(
            key=lambda record: (
                record["path_with_namespace"],
                record["branch"],
                record["advisory_type"],
            )
        )
        return records


def redact_secret_text(value, secret):
    """Replace occurrences of a configured credential in text output."""
    text = str(value)
    if not is_redactable_secret(secret):
        return text
    redacted = redact_text(text, [secret])
    return "" if redacted is None else redacted


def _redact_config_text(text, secrets):
    redacted = redact_text(str(text), secrets)
    return "" if redacted is None else redacted


def _config_secret_candidates(raw_config):
    """Extract possible credential values from raw config text.

    YAML token scanning handles block/flow mappings, quoted keys, explicit
    keys, anchors and block scalars (including documents that fail later
    during parsing); the pattern fallback covers unterminated quoted scalars
    where tokenization stops before yielding the value.
    """
    candidates = []
    block_indicators = {"|", ">", "|-", ">-", "|+", ">+"}

    def add(value):
        if (
            isinstance(value, str)
            and value.strip()
            and value not in block_indicators
            and value not in candidates
        ):
            candidates.append(value)

    tokens = []
    try:
        for token in yaml.scan(raw_config):
            tokens.append(token)
    except yaml.YAMLError:
        pass

    for index, token in enumerate(tokens):
        if not isinstance(token, yaml.tokens.ScalarToken) or token.value != "token":
            continue
        if index == 0 or not isinstance(tokens[index - 1], yaml.tokens.KeyToken):
            continue
        for candidate in tokens[index + 1 :]:
            if isinstance(candidate, yaml.tokens.ScalarToken):
                add(candidate.value)
                for line in str(candidate.value).splitlines():
                    add(line.strip())
                break
            if isinstance(
                candidate,
                (
                    yaml.tokens.KeyToken,
                    yaml.tokens.FlowEntryToken,
                    yaml.tokens.BlockEndToken,
                    yaml.tokens.FlowMappingEndToken,
                    yaml.tokens.BlockMappingStartToken,
                    yaml.tokens.FlowSequenceStartToken,
                ),
            ):
                break

    for value in _raw_token_key_candidates(raw_config):
        add(value)

    patterns = (
        "(?<![A-Za-z0-9_-])[\"\\']?token[\"\\']?[ \\t]*:[ \\t]*[\"\\']?([^\\s,\"\\'}\\]#\\n]+)",
        '(?<![A-Za-z0-9_-])["\\\']?token["\\\']?[ \\t]*:[ \\t]*"([^"\\n]*)"',
        "(?<![A-Za-z0-9_-])[\\\"']?token[\\\"']?[ \\t]*:[ \\t]*'([^'\\n]*)'",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, raw_config):
            add(match.group(1))
    block = re.search(
        "^[ \\t]*(?:-[ \\t]*)?token[ \\t]*:[ \\t]*[|>][-+]?[ \\t]*\\n((?:[ \\t]+[^\\n]*\\n?)+)",
        raw_config,
        re.MULTILINE,
    )
    if block:
        for line in block.group(1).splitlines():
            add(line.strip())
    return ordered_secrets(candidates)


def _decode_quoted_scalar(content, quote):
    if quote == '"':
        try:
            decoded = yaml.safe_load(f'"{content}"')
        except yaml.YAMLError:
            decoded = None
        if isinstance(decoded, str):
            return decoded
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                return codecs.decode(content, "unicode_escape")
        except (UnicodeError, ValueError):
            return content
    return content.replace("''", "'")


def _raw_scalar_values(text):
    """Return raw and decoded scalar candidates following a token key."""
    values = []

    def add(value):
        if isinstance(value, str) and value not in values:
            values.append(value)

    text = text.lstrip()
    if not text or text[0] in "|>":
        return values
    if text[0] == '"':
        match = re.match(r'"((?:[^"\\\n]|\\.)*)"', text)
        if match:
            fragment = match.group(1)
        else:
            fragment = text[1:].split("#", 1)[0].rstrip()
        add(fragment)
        add(_decode_quoted_scalar(fragment, '"'))
        return values
    if text[0] == "'":
        match = re.match(r"'((?:[^'\n]|'')*)'", text)
        if match:
            fragment = match.group(1)
        else:
            fragment = text[1:].strip()
        add(fragment)
        add(_decode_quoted_scalar(fragment, "'"))
        return values
    bare = re.split(r"[\s,}\]#]", text, maxsplit=1)[0]
    if bare:
        add(bare)
    return values


def _raw_token_key_candidates(raw_config):
    """Extract token values from raw text even when YAML scanning stopped early."""
    values = []
    pattern = re.compile(
        r"(?<![A-Za-z0-9_-])"
        r'(?:"(?P<double>(?:[^"\\\n]|\\.)*)"'
        r"|'(?P<single>(?:[^'\n]|'')*)'"
        r"|(?P<plain>token))"
        r"[ \t]*:(?P<rest>[^\n]*)"
    )
    for match in pattern.finditer(raw_config):
        if match.group("double") is not None:
            key = _decode_quoted_scalar(match.group("double"), '"')
        elif match.group("single") is not None:
            key = _decode_quoted_scalar(match.group("single"), "'")
        else:
            key = "token"
        if key.strip() != "token":
            continue
        values.extend(_raw_scalar_values(match.group("rest")))
    return ordered_secrets(values)


def _raw_document_candidates(raw_config):
    """Collect decoded scalars from a malformed file as conservative secrets.

    When parsing fails, the credential may live behind a representation that
    cannot be reliably identified as the token value. Treating every scalar in
    the raw text as a possible credential keeps diagnostics from echoing any
    of them.
    """
    values = []
    for match in re.finditer(r'"(?:[^"\\\n]|\\.)*"', raw_config):
        values.extend(_raw_scalar_values(match.group(0)))
    for match in re.finditer(r"'(?:[^'\n]|'')*'", raw_config):
        values.extend(_raw_scalar_values(match.group(0)))
    unquoted = re.sub(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\n]|\'\')*\'', " ", raw_config)
    for match in re.finditer(r"[^\s:,{}\[\]#?&*!|>\"']+", unquoted):
        values.append(match.group(0))
    return ordered_secrets(values)


_CONFIG_ERROR_PREFIXES = (
    "Error",
    "Invalid configuration",
    "Configuration error",
    "Config problem",
    "Config validation failed",
    "Invalid config",
    "Invalid",
    "Config invalid",
    "Bad config",
    "Bad",
    "Input invalid",
    "Load failed",
)

_FIELD_VERBS = (
    "must be",
    "must hold",
    "must name",
    "must use",
    "must list",
    "must contain",
    "must supply",
    "must accept",
    "must take",
    "needs",
    "need",
    "expects",
    "requires",
    "should be",
    "should hold",
    "accepts",
    "takes",
    "allows",
    "holds",
    "wants",
)

_LIST_KINDS = (
    "a list of strings",
    "a sequence of strings",
    "a list of text entries",
    "a sequence of text entries",
    "a list of text paths",
    "a sequence of text paths",
    "a list of text values",
    "a sequence of text values",
    "a list of words",
    "a sequence of words",
    "a list of paths",
    "a sequence of paths",
    "list of strings",
    "sequence of strings",
    "array of strings",
    "array of text entries",
    "array of text paths",
    "array of text values",
    "array of words",
    "list of text values",
    "list of paths",
    "set of strings",
    "set of text values",
    "collection of strings",
    "collection of text paths",
    "collection of text values",
    "catalog of paths",
    "series of strings",
    "inventory of paths",
)


def _field_variants(fields):
    variants = []
    for field in fields:
        for verb in _FIELD_VERBS:
            for kind in _LIST_KINDS:
                variants.append(f"{field} {verb} {kind}")
    return variants


def _excludes_bodies():
    fields = (
        "'excludes'",
        "repository exclusions",
        "the exclusions setting",
        "the exclusion-path setting",
        "exclusion paths",
        "exclude paths",
        "omit paths",
        "skip paths",
        "path skips",
        "path omissions",
        "omit list",
        "skip list",
        "exclusion list",
        "excluded paths",
        "ignored paths",
        "repository skips",
        "exclude rules",
        "skip rules",
        "omit rules",
        "exclusions",
    )
    return _field_variants(fields)


def _author_email_bodies():
    fields = (
        "'author_emails'",
        "author alias emails",
        "the author-emails setting",
        "the alias-email setting",
        "author email entries",
        "alias email entries",
        "author alias list",
        "alias emails",
        "author emails",
        "email aliases",
        "alias paths",
        "mail entries",
    )
    return _field_variants(fields)


def _invalid_yaml_bodies():
    subjects = (
        "config",
        "config file",
        "configuration file",
        "selected document",
        "supplied document",
        "document",
        "file",
        "configuration",
        "YAML document",
    )
    problems = (
        "invalid YAML syntax",
        "invalid YAML",
        "invalid syntax",
        "bad YAML syntax",
        "bad YAML",
        "invalid YAML structure",
        "YAML syntax wrong",
        "YAML syntax invalid",
        "YAML structure wrong",
        "YAML fault",
        "YAML problem",
        "YAML parse failed",
        "YAML could not be parsed",
        "cannot parse YAML",
        "failed to parse YAML",
        "not valid YAML",
        "unreadable YAML",
        "malformed YAML",
        "broken YAML",
        "config markup invalid",
        "invalid config markup",
        "invalid structure",
        "syntax wrong",
    )
    variants = [str(item) for item in problems]
    for subject in subjects:
        for problem in problems:
            variants.append(f"{problem} in {subject}")
            variants.append(f"{subject}: {problem}")
            variants.append(f"{subject} has {problem}")
    return variants


def _non_mapping_bodies():
    subjects = (
        "config",
        "config file",
        "selected file",
        "supplied document",
        "document",
        "file",
        "configuration",
        "YAML document",
    )
    requirements = (
        "must contain a YAML mapping",
        "must contain a mapping object",
        "must be a YAML mapping",
        "must be a mapping",
        "must be key-value settings",
        "must contain named settings",
        "must hold key-value settings",
        "root must be a mapping",
        "root must be key-value settings",
        "should be a mapping",
        "needs a mapping",
        "requires a mapping",
        "is not a mapping",
        "is not a key-value document",
        "is invalid for a mapping",
        "must hold map",
        "must contain map",
        "must hold record",
        "must hold dictionary",
        "must hold settings",
        "must hold named values",
        "is not a map",
        "is not a record",
        "not a mapping",
        "not a map",
    )
    variants = [str(item) for item in requirements]
    for subject in subjects:
        for requirement in requirements:
            variants.append(f"{subject} {requirement}")
    return variants


def _missing_token_bodies():
    subjects = (
        "'token'",
        "token setting",
        "token field",
        "token value",
        "login setting",
        "auth setting",
        "auth value",
        "login value",
        "credential setting",
        "login pass",
        "auth pass",
        "login",
        "login name",
        "access key",
        "API key",
        "key value",
    )
    phrases = (
        "not found in config file",
        "is missing from config file",
        "is missing",
        "not present",
        "absent",
        "is absent",
        "is required",
        "must be present",
        "must be supplied",
        "was not provided",
        "is not set",
        "is unset",
        "cannot be absent",
        "does not exist",
        "not defined",
        "is needed",
        "is compulsory",
        "is mandatory",
        "must exist",
        "is missing",
        "not supplied",
        "missing from config",
        "missing",
    )
    variants = [str(item) for item in phrases]
    for subject in subjects:
        for phrase in phrases:
            variants.append(f"{subject} {phrase}")
    return variants


def _invalid_token_bodies():
    fields = (
        "'token'",
        "the token setting",
        "token value",
        "login value",
        "login pass",
        "auth pass",
        "auth value",
        "credential value",
        "login setting",
        "login",
        "auth",
        "pass",
        "credential",
    )
    verbs = (
        "must be",
        "must hold",
        "must name",
        "must contain",
        "must supply",
        "needs",
        "requires",
        "should be",
        "accepts",
        "takes",
        "holds",
        "wants",
        "need",
    )
    kinds = (
        "a non-empty string",
        "a non-empty text value",
        "non-empty text",
        "nonblank string",
        "nonblank text",
        "non-empty value",
        "text value",
        "string value",
        "non-empty text string",
        "nonblank value",
        "non-empty string value",
        "text entry",
        "valid text",
        "present text",
        "filled text",
        "non-empty word",
        "nonblank word",
        "non-empty setting",
        "text string",
        "string text",
    )
    standalone = (
        "'token' must be a non-empty string",
        "'token' must be a non-empty text value",
        "the 'token' setting must be non-empty text",
        "provide a non-blank text value for 'token'",
        "provide a nonblank text value for 'token'",
        "token setting must be non-empty string",
        "token value must be nonblank text",
        "login pass must hold nonblank string",
        "login must hold non-empty text",
        "auth pass must hold non-empty text",
        "token must be non-empty text",
        "token must be nonblank string",
        "login pass must be present text",
        "auth pass must be present text",
        "login value must hold non-empty text",
        "token field must contain text",
        "token setting needs text",
        "token setting needs a value",
        "token value cannot be blank",
        "token value must not be blank",
        "supply nonblank text for token",
        "supply a nonblank text value for the login setting",
        "supply a nonblank text value for the auth setting",
    )
    variants = [str(item) for item in standalone]
    for field in fields:
        for verb in verbs:
            for kind in kinds:
                variants.append(f"{field} {verb} {kind}")
    return variants


def _report_conflict_bodies():
    return [
        "configured credential conflicts with mandatory report content; no report was written.",
        "configured credential conflicts with mandatory report content; no report was written",
        "credential conflicts with mandatory report content; no report was written.",
        "credential conflict in mandatory report content; no report was written.",
        "report content conflicts with the configured credential; nothing was written.",
        "the configured credential collides with mandatory report content; no report was written.",
        "could not generate report: configured credential conflicts with mandatory report content; no report was written.",
        "report failed: auth pass colliding with compulsory output; no output artifact.",
        "auth pass colliding with compulsory output; no output artifact.",
        "Report clash: login pass conflicts with mandatory output; no output artifact.",
        "Mandatory output clash with auth pass; no output artifact.",
        "Auth pass collision with mandatory output; no artifact.",
        "No report: auth pass collision with compulsory output.",
        "No artifact: auth pass collision with compulsory output.",
        "Output collision with login pass; no artifact.",
        "Login pass collision; no output artifact.",
    ]


_REPORT_ERROR_PREFIXES = (
    "Error",
    "Report error",
    "Report failed",
    "Report problem",
    "Fail",
    "Invalid report",
    "Output failed",
    "Bad report",
)


def _with_position(bodies, position):
    if not position:
        return list(bodies)
    return [f"{body}{position}" for body in bodies] + list(bodies)


def _parse_position(mark):
    """Return a safe one-based position suffix when the mark is usable."""
    if mark is None:
        return ""
    line = getattr(mark, "line", None)
    column = getattr(mark, "column", None)
    if isinstance(line, bool) or isinstance(column, bool):
        return ""
    if not isinstance(line, int) or not isinstance(column, int):
        return ""
    if line < 0 or column < 0:
        return ""
    return f" (line {line + 1}, column {column + 1})"


def _safe_config_message(bodies, secrets, prefixes=_CONFIG_ERROR_PREFIXES):
    """Pick an actionable diagnostic verified against every active candidate.

    Returns ``None`` when no controlled wording and no verified substitution
    remains, so callers suppress the unsafe text while preserving exit 1.
    """
    if isinstance(bodies, str):
        bodies = [bodies]
    active = ordered_secrets(secrets)
    for prefix in prefixes:
        if any(secret in prefix for secret in active):
            continue
        for body in bodies:
            if any(secret in body for secret in active):
                continue
            message = f"{prefix}: {body}"
            if not any(secret in message for secret in active):
                return message
    for prefix in prefixes:
        for body in bodies:
            candidate = f"{prefix}: {body}"
            redacted = redact_text(candidate, active)
            if redacted and not any(secret in redacted for secret in active):
                return redacted
    return None


class _RenderedHTMLProbe(HTMLParser):
    """Collect decoded rendered text and attribute values for safety checks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts = []
        self.attribute_values = []

    def handle_data(self, data):
        self.text_parts.append(data)

    def handle_starttag(self, tag, attrs):
        for _name, value in attrs:
            if value is not None:
                self.attribute_values.append(value)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def _report_contains_secret(source, secret):
    if not is_redactable_secret(secret):
        return False
    if secret in source:
        return True
    probe = _RenderedHTMLProbe()
    try:
        probe.feed(source)
        probe.close()
    except Exception:
        return True
    if any(secret in part for part in probe.text_parts):
        return True
    if any(secret in value for value in probe.attribute_values):
        return True
    return secret in "".join(probe.text_parts)


_REPORT_FAILURE_VARIANTS = (
    "Could not {action}",
    "Report {action} failed",
    "Report output failed",
    "Report error",
    "Output withheld",
    "Operation failed",
    "Output unavailable",
    "n/a",
)


def _report_failure_message(action, detail, secret):
    """Return credential-free failure wording for a report read/write error.

    Returns ``""`` when no safe wording remains so the caller can suppress it.
    """
    active = is_redactable_secret(secret)
    clean_detail = str(detail)
    if active:
        clean = redact_text(clean_detail, [secret])
        clean_detail = clean if clean is not None else None
    candidates = []
    if clean_detail:
        candidates.append(f"Could not {action}: {clean_detail}")
    candidates.extend(
        variant.format(action=action) for variant in _REPORT_FAILURE_VARIANTS
    )
    if not active:
        return candidates[0]
    for candidate in candidates:
        if secret not in candidate:
            return candidate
    return ""


def normalize_excludes(excludes):
    prefixes = []
    seen = set()
    for exclude in excludes or []:
        if not isinstance(exclude, str):
            continue
        prefix = exclude.strip().strip("/").strip()
        if not prefix or prefix in seen:
            continue
        seen.add(prefix)
        prefixes.append(prefix)
    return prefixes


def is_excluded_path(path, prefixes):
    normalized = str(path).strip().strip("/")
    return any(
        prefix and (normalized == prefix or normalized.startswith(f"{prefix}/"))
        for prefix in prefixes
    )


def parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=datetime.timezone.utc)
        return moment.astimezone(datetime.timezone.utc)
    except (ValueError, OverflowError):
        return None


def is_full_commit_id(value):
    return (
        isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{40}", value) is not None
    )


def is_zero_sha(value):
    return not value or set(str(value)) == {"0"}


def normalize_positive_id(value):
    """Return a canonical positive decimal ID string, or None when unusable."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        if value <= 0:
            return None
        try:
            return str(value)
        except ValueError:
            return None
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"[0-9]+", text):
            normalized = text.lstrip("0")
            if normalized:
                return normalized
    return None


MERGE_REQUEST_REFERENCE_PATTERN = re.compile(r"See merge request ([^\s!]+)!([0-9]+)")
MAX_MERGE_REQUEST_REFERENCES = 5


def parse_merge_request_references(message):
    """Return distinct default GitLab merge-request references in a message."""
    if not isinstance(message, str):
        return []
    references = []
    seen = set()
    for match in MERGE_REQUEST_REFERENCE_PATTERN.finditer(message):
        path = match.group(1)
        iid = normalize_positive_id(match.group(2))
        if not path or iid is None:
            continue
        key = (path, iid)
        if key in seen:
            continue
        seen.add(key)
        references.append(key)
    return references


def _is_valid_git_branch_name(name):
    if (
        not name
        or name == "@"
        or name.startswith("-")
        or name.startswith("/")
        or name.endswith("/")
        or name.endswith(".")
        or ".." in name
        or "@{" in name
        or "//" in name
    ):
        return False
    if any(ch in " ~^:?*[\\" or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in name):
        return False
    for part in name.split("/"):
        if not part or part == "." or part.startswith(".") or part.endswith(".lock"):
            return False
    return True


def branch_from_push_ref(push_ref):
    if not isinstance(push_ref, str) or not push_ref.strip():
        return None
    ref = push_ref.strip()
    if ref.startswith("refs/heads/"):
        name = ref[len("refs/heads/") :]
        if name == "refs" or name.startswith("refs/"):
            return None
    elif ref.startswith("refs/"):
        return None
    else:
        name = ref
    if not _is_valid_git_branch_name(name):
        return None
    return name


def format_diff(diff_list):
    parts = []
    for entry in diff_list:
        if not isinstance(entry, dict):
            continue
        old_path = entry.get("old_path")
        new_path = entry.get("new_path")
        if entry.get("renamed_file"):
            header = f"--- [RENAMED] {old_path} -> {new_path} ---"
        elif entry.get("deleted_file"):
            header = f"--- [DELETED] {old_path} ---"
        elif entry.get("new_file"):
            header = f"--- [ADDED] {new_path} ---"
        else:
            header = f"--- [MODIFIED] {new_path or old_path} ---"
        old_mode = entry.get("a_mode")
        new_mode = entry.get("b_mode")
        if old_mode and new_mode and old_mode != new_mode:
            header = f"{header}\nmode: {old_mode} -> {new_mode}"
        parts.append(f"{header}\n{entry.get('diff')}")
    return "\n\n".join(parts)


class KuperService:
    """Business operations for config loading and GitLab commit collection."""

    def __init__(
        self,
        http_client=None,
        yaml_module=yaml,
        clock=time.monotonic,
        sleeper=time.sleep,
        wall_clock=time.time,
    ):
        self.http_client = http_client
        self.yaml_module = yaml_module
        self.clock = clock
        self.sleeper = sleeper
        self.wall_clock = wall_clock
        self.transport = None

    def create_transport(self, instance_url, token):
        transport = GitLabTransport(
            instance_url,
            token,
            http_client=self.http_client,
            clock=self.clock,
            sleeper=self.sleeper,
            wall_clock=self.wall_clock,
        )
        self.transport = transport
        return transport

    def _active_transport(self, instance_url, token, transport=None):
        if transport is not None:
            self.transport = transport
            return transport
        if self.transport is None:
            return self.create_transport(instance_url, token)
        return self.transport

    def get_config(self, config_path="config.yaml"):
        """Read the configuration file."""
        if not os.path.exists(config_path):
            print(f"Error: Config file not found at '{config_path}'")
            sys.exit(1)

        try:
            with open(config_path, "r", encoding="utf-8") as config_file:
                raw_config = config_file.read()
        except UnicodeDecodeError:
            sys.exit(f"Error: Could not decode config file at '{config_path}' as UTF-8")
        except OSError:
            sys.exit(
                f"Error: Could not read config file at '{config_path}' "
                "(access error)"
            )

        candidates = _config_secret_candidates(raw_config)

        def fail(bodies, *secrets) -> NoReturn:
            secrets_list = (*secrets, *candidates)
            message = _safe_config_message(bodies, secrets_list)
            if message is None:
                sys.exit(1)
            sys.exit(message)

        try:
            config = self.yaml_module.safe_load(raw_config)
        except (yaml.YAMLError, ValueError, OverflowError, RecursionError) as error:
            position = _parse_position(getattr(error, "problem_mark", None))
            yaml_bodies = [
                "invalid YAML in config file",
                "invalid YAML syntax in the selected document",
                "invalid syntax in config file",
                "invalid syntax in the supplied document",
                "config file could not be parsed as YAML",
                "config file could not be parsed",
                "the supplied file has invalid syntax",
                "the supplied document could not be parsed",
            ]
            yaml_bodies.extend(_invalid_yaml_bodies())
            fail(
                _with_position(yaml_bodies, position),
                *_raw_document_candidates(raw_config),
            )

        if not isinstance(config, dict):
            bodies = [
                "config file must contain a YAML mapping",
                "config file must contain a mapping object",
                "config file must be a YAML document with named settings",
                "config file root must be a key-value YAML document",
                "the selected file must contain key-value settings",
                "the supplied document must be a mapping of settings",
            ]
            bodies.extend(_non_mapping_bodies())
            fail(bodies)

        if "token" not in config:
            bodies = [
                "'token' not found in config file.",
                "required 'token' setting is missing from config file.",
                "config file does not define the required 'token' setting.",
            ]
            bodies.extend(_missing_token_bodies())
            message = _safe_config_message(bodies, candidates)
            if message is not None:
                print(message)
            sys.exit(1)

        token = config["token"]
        if not isinstance(token, str) or not token.strip():
            fail(
                [
                    "'token' must be a non-empty string",
                    "'token' must be a non-empty text value",
                    "the 'token' setting must be non-empty text",
                    "provide a non-blank text value for 'token'",
                ]
                + _invalid_token_bodies(),
                token,
            )

        field_types = (
            "a list of strings",
            "a sequence of strings",
            "a list of text entries",
            "a sequence of text entries",
            "a list of text paths",
            "a sequence of text paths",
        )
        excludes = config.get("excludes", [])
        if not isinstance(excludes, list) or not all(
            isinstance(exclude, str) for exclude in excludes
        ):
            bodies = [
                f"{field} must be {kind}"
                for field in (
                    "'excludes'",
                    "repository exclusions",
                    "the exclusions setting",
                    "the exclusion-path setting",
                )
                for kind in field_types
            ]
            bodies.extend(_excludes_bodies())
            fail(bodies, token)

        author_emails = config.get("author_emails", [])
        if not isinstance(author_emails, list) or not all(
            isinstance(email, str) for email in author_emails
        ):
            bodies = [
                f"{field} must be {kind}"
                for field in (
                    "'author_emails'",
                    "author alias emails",
                    "the author-emails setting",
                    "the alias-email setting",
                )
                for kind in field_types
            ]
            bodies.extend(_author_email_bodies())
            fail(bodies, token)

        return config

    def get_current_user(self, instance_url, token, transport=None):
        """Fetch current user's profile details through the governed transport."""
        transport = self._active_transport(instance_url, token, transport)
        try:
            data = transport.get_json(
                "/api/v4/user", timeout=10, context="GitLab user profile"
            )
        except GitLabTransportError as error:
            print(
                f"Error fetching current user details: "
                f"{redact_secret_text(error, token)}"
            )
            return None
        if not isinstance(data, dict):
            print("Error fetching current user details: unexpected response")
            return None
        return data

    def get_gitlab_commits(
        self,
        instance_url,
        token,
        start_date,
        user_email,
        excludes=None,
        fetch_diffs=False,
        end_date=None,
        aliases=None,
        transport=None,
        run_started_at=None,
        period=None,
    ):
        """Collect verified commit rows and coverage for the reporting period."""
        instance_url = instance_url.rstrip("/")
        exclude_prefixes = normalize_excludes(excludes)
        primary_email = str(user_email).strip()
        clean_aliases = sorted(
            {
                str(alias).strip()
                for alias in (aliases or [])
                if isinstance(alias, str)
                and str(alias).strip()
                and str(alias).strip().lower() != primary_email.lower()
            },
            key=str.lower,
        )
        accepted_authors = [primary_email] + clean_aliases
        allowed_emails = {email.lower() for email in accepted_authors}
        transport = self._active_transport(instance_url, token, transport)
        if run_started_at is None:
            run_started_at = datetime.datetime.now(datetime.timezone.utc)
        if run_started_at.tzinfo is None:
            run_started_at = run_started_at.replace(tzinfo=datetime.timezone.utc)
        if period is None:
            from .cli import build_report_period

            period = build_report_period(start_date, end_date, now=run_started_at)

        gaps = []
        gap_keys = set()
        advisories = _AdvisoryLedger()

        def add_gap(stage, scope, reason, description):
            key = (stage, scope, reason)
            if key in gap_keys:
                return
            gap_keys.add(key)
            gaps.append(
                {
                    "stage": stage,
                    "scope": scope,
                    "reason": reason,
                    "description": description,
                }
            )

        # 1. Discover push events in the padded Activity window, then filter by
        # the exact UTC period.
        events_params = {
            "after": (period.start_date - datetime.timedelta(days=1)).isoformat(),
            "per_page": 100,
        }
        if period.end_date is not None:
            before_day = period.end_date + datetime.timedelta(days=1)
        else:
            before_day = period.cutoff.astimezone(datetime.timezone.utc).date() + (
                datetime.timedelta(days=1)
            )
        events_params["before"] = before_day.isoformat()

        pushes = []
        try:
            events = transport.get_paginated(
                "/api/v4/events",
                params=events_params,
                context="GitLab events",
            )
        except GitLabTransportError as error:
            add_gap(
                "activity",
                f"{instance_url} events",
                "push activity unavailable",
                f"Could not read the Activity push events for the period: {error}",
            )
            events = []

        for index, event in enumerate(events, start=1):
            if not isinstance(event, dict):
                add_gap(
                    "discovery",
                    f"activity entry {index}",
                    "malformed activity entry",
                    "An Activity response entry is not an object, so its push "
                    "evidence cannot be evaluated and coverage is incomplete.",
                )
                continue
            action_name = str(event.get("action_name") or "").strip().lower()
            push_data = event.get("push_data")
            looks_like_push = (
                "push_data" in event
                or "pushed" in action_name
                or action_name in {"deleted", "removed"}
            )
            if not looks_like_push:
                continue
            pid = normalize_positive_id(event.get("project_id"))
            event_id = normalize_positive_id(event.get("id"))
            event_ref = (
                f"event {event_id}"
                if event_id is not None
                else f"activity entry {index}"
            )
            ref_type = ""
            ref_text = None
            if isinstance(push_data, dict):
                raw_ref_type = push_data.get("ref_type")
                if isinstance(raw_ref_type, str):
                    ref_type = raw_ref_type.strip().lower()
                raw_ref = push_data.get("ref")
                if isinstance(raw_ref, str):
                    ref_text = raw_ref.strip()
            if ref_type == "tag" or (
                isinstance(ref_text, str) and ref_text.startswith("refs/tags/")
            ):
                continue
            moment = parse_timestamp(event.get("created_at"))
            if moment is not None and not period.contains(moment):
                continue
            if pid is None:
                add_gap(
                    "discovery",
                    event_ref,
                    "missing project reference",
                    "A push event lacks a usable project reference, so its "
                    "repository cannot be scoped or verified.",
                )
                continue
            if moment is None:
                add_gap(
                    "discovery",
                    f"project {pid} {event_ref}",
                    "missing event timestamp",
                    "A push event lacks a usable timestamp, so in-period "
                    "membership cannot be verified.",
                )
                continue
            if not isinstance(push_data, dict):
                add_gap(
                    "discovery",
                    f"project {pid} {event_ref}",
                    "missing push metadata",
                    "A push event carries no push_data block, so its branch "
                    "and range cannot be verified.",
                )
                continue
            ref = push_data.get("ref")
            if not isinstance(ref, str) or not ref.strip():
                add_gap(
                    "discovery",
                    f"project {pid} {event_ref}",
                    "missing branch reference",
                    "A push event does not identify a branch, so KUPer cannot "
                    "choose a bounded branch to verify.",
                )
                continue
            branch = branch_from_push_ref(ref)
            if not branch:
                add_gap(
                    "discovery",
                    f"project {pid} {event_ref}",
                    "invalid branch reference",
                    "A push event identifies a branch reference that is not a "
                    "valid Git branch name, so KUPer cannot choose a bounded "
                    "branch to verify.",
                )
                continue
            before = push_data.get("commit_from", push_data.get("before"))
            after = push_data.get("commit_to", push_data.get("after"))
            pushes.append(
                {
                    "event_id": event_id,
                    "activity_ordinal": index,
                    "project_id": pid,
                    "branch": branch,
                    "timestamp": moment,
                    "action": str(push_data.get("action") or "").strip().lower(),
                    "action_name": action_name,
                    "commit_count": push_data.get("commit_count"),
                    "commit_count_present": "commit_count" in push_data,
                    "commit_from_present": "commit_from" in push_data,
                    "commit_from_raw": push_data.get("commit_from"),
                    "before": before.strip() if isinstance(before, str) else None,
                    "after": after.strip() if isinstance(after, str) else None,
                }
            )

        # 2. Project metadata and exclusions before any branch/MR/diff lookup.
        project_ids = sorted({push["project_id"] for push in pushes})
        projects = {}
        excluded_projects = set()
        skipped_reports = set()
        for pid in project_ids:
            if transport.terminal_error is not None:
                break
            try:
                data = transport.get_json(
                    f"/api/v4/projects/{pid}",
                    context=f"project metadata for project {pid}",
                )
            except GitLabTransportError as error:
                projects[pid] = None
                add_gap(
                    "project metadata",
                    f"project {pid}",
                    "metadata unavailable",
                    f"Could not read project {pid} metadata to verify its path "
                    f"and exclusions: {error}",
                )
                continue
            path = data.get("path_with_namespace") if isinstance(data, dict) else None
            if not isinstance(path, str) or not path.strip():
                projects[pid] = None
                add_gap(
                    "project metadata",
                    f"project {pid}",
                    "missing project path",
                    f"Project {pid} metadata lacks path_with_namespace, so its "
                    "scope and exclusions cannot be verified.",
                )
                continue
            projects[pid] = {
                "id": pid,
                "path": path.strip(),
                "default_branch": (
                    data.get("default_branch")
                    if isinstance(data.get("default_branch"), str)
                    else None
                ),
            }
            if is_excluded_path(path, exclude_prefixes):
                excluded_projects.add(pid)
                if path not in skipped_reports:
                    skipped_reports.add(path)
                    print(
                        f"INFO: Skipping repository "
                        f"'{redact_secret_text(path, token)}' (excluded)."
                    )

        included_pids = sorted(
            pid
            for pid, data in projects.items()
            if data is not None and pid not in excluded_projects
        )
        discovered_branches = {}
        for push in pushes:
            if push["project_id"] in included_pids:
                discovered_branches.setdefault(push["project_id"], set()).add(
                    push["branch"]
                )

        # 3. Direct push-range evidence via revision-range commit lists. This
        # avoids diff-producing compare responses when optional diffs are off.
        range_support = RANGE_CAPABILITY_UNCHECKED
        range_cache = {}
        reverse_range_cache = {}
        classification_cache = {}
        merge_request_detail_cache = {}

        def ensure_range_support(pid, sample_sha):
            nonlocal range_support
            if range_support == RANGE_CAPABILITY_SUPPORTED:
                return True
            if range_support in {
                RANGE_CAPABILITY_UNSUPPORTED,
                RANGE_CAPABILITY_UNAVAILABLE,
            }:
                return False
            if transport.terminal_error is not None:
                range_support = RANGE_CAPABILITY_UNAVAILABLE
                return False
            try:
                probe = transport.get_paginated(
                    f"/api/v4/projects/{pid}/repository/commits",
                    params={
                        "ref_name": f"{sample_sha}..{sample_sha}",
                        "per_page": 1,
                    },
                    context="push range capability check",
                )
            except GitLabTransportError as error:
                range_support = RANGE_CAPABILITY_UNAVAILABLE
                add_gap(
                    "push evidence",
                    "push range capability",
                    "push range API unavailable",
                    "GitLab revision-range commit evidence could not be "
                    "verified for this run; KUPer will not fall back to "
                    f"diff-producing repository comparisons: {error}",
                )
                return False
            if probe:
                range_support = RANGE_CAPABILITY_UNSUPPORTED
                add_gap(
                    "push evidence",
                    "push range capability",
                    "push range API unsupported",
                    "The GitLab instance returned commits for an empty revision "
                    "range, so direct push-range evidence is not supported by "
                    "this API/version. KUPer will not claim conformance or fall "
                    "back to diff-producing repository comparisons.",
                )
                return False
            range_support = RANGE_CAPABILITY_SUPPORTED
            return True

        def read_range(pid, before, after):
            key = (pid, before, after)
            if key in range_cache:
                return range_cache[key]
            try:
                entries = transport.get_paginated(
                    f"/api/v4/projects/{pid}/repository/commits",
                    params={
                        "ref_name": f"{before}..{after}",
                        "per_page": 100,
                    },
                    context=(f"push range {before[:8]}..{after[:8]} in project {pid}"),
                )
            except GitLabTransportError as error:
                range_cache[key] = ("error", str(error))
                return range_cache[key]
            range_cache[key] = ("ok", entries)
            return range_cache[key]

        def read_reverse_range(pid, after, before):
            key = (pid, after, before)
            if key in reverse_range_cache:
                return reverse_range_cache[key]
            try:
                entries = transport.get_list_page(
                    f"/api/v4/projects/{pid}/repository/commits",
                    params={
                        "ref_name": f"{after}..{before}",
                        "per_page": 1,
                    },
                    context=(
                        f"reverse push range {after[:8]}..{before[:8]} "
                        f"in project {pid}"
                    ),
                )
            except GitLabTransportError as error:
                reverse_range_cache[key] = ("error", str(error))
                return reverse_range_cache[key]
            if entries:
                reverse_range_cache[key] = ("rewrite", None)
            else:
                reverse_range_cache[key] = ("fast_forward", None)
            return reverse_range_cache[key]

        def classify_commit(pid, sha):
            key = (pid, sha)
            if key in classification_cache:
                return classification_cache[key]
            context = (
                f"merge request classification for commit {sha[:8]} in project {pid}"
            )
            try:
                data = transport.get_paginated(
                    f"/api/v4/projects/{pid}/repository/commits/"
                    f"{sha}/merge_requests",
                    params={"per_page": 100},
                    context=context,
                )
            except GitLabTransportError as error:
                classification = {
                    "status": "unavailable",
                    "reason": "commit classification unavailable",
                    "detail": str(error),
                }
                classification_cache[key] = classification
                return classification
            if not isinstance(data, list):
                classification = {
                    "status": "unavailable",
                    "reason": "commit classification unavailable",
                    "detail": "expected a list response",
                }
                classification_cache[key] = classification
                return classification
            for item in data:
                if not isinstance(item, dict):
                    classification = {
                        "status": "unavailable",
                        "reason": "malformed classification response",
                        "detail": (
                            "contained a non-object entry; generated result "
                            "status cannot be verified."
                        ),
                    }
                    classification_cache[key] = classification
                    return classification
            field_problems = []
            for merge_request in data:
                for field in ("merge_commit_sha", "squash_commit_sha"):
                    if field not in merge_request:
                        field_problems.append(f"missing {field}")
                        continue
                    value = merge_request[field]
                    if value is None:
                        continue
                    if not is_full_commit_id(value):
                        field_problems.append(f"malformed {field}")
            if field_problems:
                classification = {
                    "status": "unavailable",
                    "reason": "malformed classification response",
                    "detail": (
                        "had missing or malformed merge/squash fields "
                        f"({'; '.join(field_problems)}); generated result "
                        "status cannot be established."
                    ),
                }
                classification_cache[key] = classification
                return classification
            generated = False
            target_branches = set()
            source_branches = set()
            for merge_request in data:
                for field in ("merge_commit_sha", "squash_commit_sha"):
                    value = merge_request[field]
                    if isinstance(value, str) and value.lower() == sha.lower():
                        generated = True
                source_branch = branch_from_push_ref(merge_request.get("source_branch"))
                target_branch = branch_from_push_ref(merge_request.get("target_branch"))
                if source_branch:
                    source_branches.add(source_branch)
                if target_branch:
                    target_branches.add(target_branch)
            classification = {
                "status": "ok",
                "generated": generated,
                "empty": len(data) == 0,
                "source_branches": source_branches,
                "target_branches": target_branches,
            }
            classification_cache[key] = classification
            return classification

        def read_merge_request_detail(path, iid):
            key = (path, iid)
            if key in merge_request_detail_cache:
                return merge_request_detail_cache[key]
            context = f"merge request {iid} detail for {path}"
            try:
                data = transport.get_json(
                    f"/api/v4/projects/"
                    f"{urllib.parse.quote(path, safe='')}/merge_requests/{iid}",
                    context=context,
                )
            except GitLabTransportError as error:
                detail_result = {
                    "status": "unavailable",
                    "reason": "commit classification unavailable",
                    "detail": str(error),
                }
                merge_request_detail_cache[key] = detail_result
                return detail_result
            field_problems = []
            for field in ("merge_commit_sha", "squash_commit_sha"):
                if field not in data:
                    field_problems.append(f"missing {field}")
                    continue
                value = data[field]
                if value is None:
                    continue
                if not is_full_commit_id(value):
                    field_problems.append(f"malformed {field}")
            if field_problems:
                detail_result = {
                    "status": "unavailable",
                    "reason": "malformed classification response",
                    "detail": (
                        "had missing or malformed merge/squash fields "
                        f"({'; '.join(field_problems)}); generated result "
                        "status cannot be established."
                    ),
                }
                merge_request_detail_cache[key] = detail_result
                return detail_result
            detail_result = {
                "status": "ok",
                "merge_commit_sha": data["merge_commit_sha"],
                "squash_commit_sha": data["squash_commit_sha"],
            }
            merge_request_detail_cache[key] = detail_result
            return detail_result

        occurrences = []

        def report_classification_gap(sha, event_label, classification):
            if classification["reason"] == "commit classification unavailable":
                description = (
                    f"Could not verify whether commit {sha[:8]} in "
                    f"{event_label} is a generated merge or squash "
                    f"result: {classification['detail']}"
                )
            else:
                description = (
                    f"Merge request classification for commit {sha[:8]} "
                    f"in {event_label} {classification['detail']}"
                )
            add_gap(
                "commit classification",
                event_label,
                classification["reason"],
                description,
            )

        def record_valid_entries(pid, event_label, branch, push, valid_entries):
            """Apply existing author, classification and occurrence rules."""
            path = projects[pid]["path"]
            for sha, entry, is_merge_commit in valid_entries:
                if transport.terminal_error is not None:
                    break
                author_email = entry.get("author_email").strip().lower()
                if author_email not in allowed_emails:
                    committer_email = entry.get("committer_email")
                    if (
                        isinstance(committer_email, str)
                        and "@" in committer_email
                        and committer_email.strip().lower() in allowed_emails
                    ):
                        advisories.record_third_party_commit(path, branch, sha)
                    continue
                classification = classify_commit(pid, sha)
                if classification["status"] != "ok":
                    report_classification_gap(sha, event_label, classification)
                    if transport.terminal_error is not None:
                        break
                    continue
                if classification["generated"]:
                    continue
                if is_merge_commit:
                    continue
                if classification["empty"]:
                    message = entry.get("message")
                    if not isinstance(message, str):
                        report_classification_gap(
                            sha,
                            event_label,
                            {
                                "status": "unavailable",
                                "reason": "malformed classification response",
                                "detail": (
                                    "had a missing or non-string commit message "
                                    "field (message); generated result status "
                                    "cannot be established without the full "
                                    "commit message."
                                ),
                            },
                        )
                        if transport.terminal_error is not None:
                            break
                        continue
                    references = parse_merge_request_references(message)
                    matched = False
                    failed = None
                    for reference_path, iid in references[
                        :MAX_MERGE_REQUEST_REFERENCES
                    ]:
                        detail = read_merge_request_detail(reference_path, iid)
                        if detail["status"] != "ok":
                            failed = detail
                            break
                        for field in ("merge_commit_sha", "squash_commit_sha"):
                            value = detail[field]
                            if isinstance(value, str) and value.lower() == sha.lower():
                                matched = True
                                break
                        if matched:
                            break
                    if failed is not None:
                        report_classification_gap(sha, event_label, failed)
                        if transport.terminal_error is not None:
                            break
                        continue
                    if matched:
                        continue
                occurrence_source = "ordinary"
                if branch in classification["target_branches"]:
                    occurrence_source = "target"
                elif branch in classification["source_branches"]:
                    occurrence_source = "source"
                occurrences.append(
                    {
                        "sha": sha,
                        "short_sha": (
                            entry.get("short_id")
                            if isinstance(entry.get("short_id"), str)
                            and entry.get("short_id")
                            else sha[:8]
                        ),
                        "author_email": entry.get("author_email").strip(),
                        "message": str(
                            entry.get("message") or entry.get("title") or ""
                        ).strip(),
                        "web_url": self._commit_url(
                            instance_url, projects[pid], sha, entry
                        ),
                        "project_id": pid,
                        "repo_name": path,
                        "branch": branch,
                        "timestamp": push["timestamp"],
                        "event_id": push.get("event_id"),
                        "source": occurrence_source,
                    }
                )

        for push in pushes:
            if transport.terminal_error is not None:
                break
            pid = push["project_id"]
            if pid not in included_pids:
                continue
            path = projects[pid]["path"]
            branch = push["branch"]
            event_label = f"{path}@{branch}"
            if push.get("event_id") is not None:
                event_label = f"{event_label} event {push['event_id']}"
            elif push.get("activity_ordinal") is not None:
                event_label = f"{event_label} activity entry {push['activity_ordinal']}"
            action = push["action"]
            action_name = push.get("action_name", "")
            before, after = push["before"], push["after"]
            deletion_signal = action in {"removed", "deleted"} or action_name in {
                "deleted",
                "removed",
            }
            if deletion_signal:
                contradictory = []
                insufficient = []
                if action not in {"removed", "deleted"} or action_name not in {
                    "deleted",
                    "removed",
                }:
                    contradictory.append(
                        f"action '{action}' and action_name '{action_name}' do "
                        "not both establish a deletion"
                    )
                if after not in (None, "") and not is_zero_sha(after):
                    contradictory.append(
                        "the deletion event reported an after-commit value"
                    )
                commit_count = push.get("commit_count")
                if isinstance(commit_count, int) and not isinstance(commit_count, bool):
                    if commit_count != 0:
                        contradictory.append(f"commit_count={commit_count} is not zero")
                else:
                    insufficient.append(
                        "commit_count is missing or is not an integer zero"
                    )
                if is_zero_sha(before) or not is_full_commit_id(before):
                    insufficient.append(
                        "the previous tip is missing or not a full commit SHA"
                    )
                if contradictory or insufficient:
                    reason = (
                        "contradictory deletion evidence"
                        if contradictory
                        else "insufficient deletion evidence"
                    )
                    problems = "; ".join(contradictory + insufficient)
                    add_gap(
                        "push evidence",
                        event_label,
                        reason,
                        "Branch deletion metadata could not be verified as a "
                        f"deletion adding no commits: {problems}.",
                    )
                    continue
                # A consistently confirmed branch deletion adds no commits.
                continue
            if is_zero_sha(after):
                add_gap(
                    "push evidence",
                    event_label,
                    "missing after commit",
                    "The push event has no usable after-commit identifier, so "
                    "its added commits cannot be verified.",
                )
                continue
            if not is_full_commit_id(after):
                add_gap(
                    "push evidence",
                    event_label,
                    "invalid after commit identifier",
                    "The push event's after-commit value is not a full "
                    "40-character SHA, so its added commits cannot be verified.",
                )
                continue
            after = after.lower()
            raw_from = push.get("commit_from_raw")
            creation_base_verified = (
                action == "created"
                and bool(push.get("commit_from_present"))
                and (
                    raw_from is None
                    or (is_full_commit_id(raw_from) and is_zero_sha(raw_from))
                )
            )
            if creation_base_verified:
                commit_count = push.get("commit_count")
                if (
                    isinstance(commit_count, int)
                    and not isinstance(commit_count, bool)
                    and commit_count == 0
                ):
                    # A verified branch creation declaring zero commits adds
                    # no commits and needs no further evidence reads.
                    continue
                if (
                    isinstance(commit_count, int)
                    and not isinstance(commit_count, bool)
                    and 1 <= commit_count <= 30
                ):
                    staged = []
                    requested = after
                    failed = False
                    walked = set()
                    for position in range(commit_count):
                        can_final = position == commit_count - 1
                        try:
                            obj = transport.get_json(
                                f"/api/v4/projects/{pid}/repository/commits/"
                                f"{requested}",
                                params={"stats": "false"},
                                context=(
                                    f"branch creation commit {requested[:8]} "
                                    f"in {event_label}"
                                ),
                            )
                        except GitLabTransportError:
                            failed = True
                            break
                        if not isinstance(obj, dict):
                            failed = True
                            break
                        raw_id = obj.get("id")
                        if not is_full_commit_id(raw_id) or raw_id.lower() != requested:
                            failed = True
                            break
                        author_email = obj.get("author_email")
                        if (
                            not isinstance(author_email, str)
                            or "@" not in author_email.strip()
                        ):
                            failed = True
                            break
                        parents = obj.get("parent_ids")
                        if not isinstance(parents, list) or not all(
                            is_full_commit_id(parent_sha)
                            and not is_zero_sha(parent_sha)
                            for parent_sha in parents
                        ):
                            failed = True
                            break
                        if len(parents) > 1:
                            failed = True
                            break
                        if requested in walked:
                            failed = True
                            break
                        walked.add(requested)
                        if any(parent_sha.lower() in walked for parent_sha in parents):
                            failed = True
                            break
                        if not parents and not can_final:
                            failed = True
                            break
                        staged.append((requested, obj, False))
                        if can_final:
                            break
                        requested = parents[0].lower()
                    if failed:
                        add_gap(
                            "push evidence",
                            event_label,
                            "unverified branch creation",
                            "The branch-creation push's declared commits could "
                            "not be verified from the recorded tip, so no "
                            "commits from this push were credited.",
                        )
                        continue
                    record_valid_entries(pid, event_label, branch, push, staged)
                    if transport.terminal_error is not None:
                        break
                    continue
                add_gap(
                    "push evidence",
                    event_label,
                    "unverified branch creation",
                    "The branch-creation push declares a commit count that is "
                    "missing, malformed or outside the supported range of 0 or "
                    "1-30 commits, so the commits added by this push cannot be "
                    "verified.",
                )
                continue
            if is_zero_sha(before):
                add_gap(
                    "push evidence",
                    event_label,
                    "unverified branch creation",
                    "The push created or rewrote a branch without a verified "
                    "base. Merge request membership alone does not establish "
                    "membership in this observed push.",
                )
                continue
            if not is_full_commit_id(before):
                add_gap(
                    "push evidence",
                    event_label,
                    "invalid before commit identifier",
                    "The push event's before-commit value is not a full "
                    "40-character SHA, so its range cannot be verified.",
                )
                continue
            before = before.lower()
            if before == after:
                if push.get("commit_count_present"):
                    commit_count = push.get("commit_count")
                    if not (
                        isinstance(commit_count, int)
                        and not isinstance(commit_count, bool)
                        and commit_count == 0
                    ):
                        add_gap(
                            "push evidence",
                            event_label,
                            "contradictory equal-tip evidence",
                            "The push event reports equal before and after "
                            "commits but declares a commit count that is not "
                            "integer zero, so whether it added commits cannot "
                            "be verified.",
                        )
                continue
            if not ensure_range_support(pid, before):
                add_gap(
                    "push evidence",
                    event_label,
                    "push range unverifiable",
                    "Direct push-range membership cannot be established on "
                    "this GitLab API/version without diff-producing "
                    "comparisons; this push remains unresolved.",
                )
                continue
            state, value = read_range(pid, before, after)
            if state != "ok":
                add_gap(
                    "push evidence",
                    event_label,
                    "unverified push range",
                    f"Could not read commits added by this push through the "
                    f"direct revision range ({value}). Merge request "
                    "membership is not treated as proof of push membership.",
                )
                continue

            valid_entries = []
            for entry in value:
                if not isinstance(entry, dict):
                    add_gap(
                        "push evidence",
                        event_label,
                        "malformed commit entry",
                        f"Commit range response for {path} contained a "
                        "non-object entry; affected commits could not be "
                        "verified.",
                    )
                    continue
                raw_id = entry.get("id")
                if not is_full_commit_id(raw_id):
                    add_gap(
                        "push evidence",
                        event_label,
                        "invalid full commit identifier",
                        f"Commit range response for {path} contained an "
                        "identifier that is not a full 40-character SHA; it "
                        "was not reported.",
                    )
                    continue
                sha = raw_id.lower()
                author_email = entry.get("author_email")
                if not isinstance(author_email, str) or "@" not in author_email.strip():
                    add_gap(
                        "push evidence",
                        event_label,
                        "missing author identity",
                        f"Commit {sha[:8]} in {path} lacks a usable author "
                        "email; authorship could not be verified.",
                    )
                    continue
                raw_parents = entry.get("parent_ids")
                if not isinstance(raw_parents, list) or not all(
                    is_full_commit_id(parent_sha) for parent_sha in raw_parents
                ):
                    add_gap(
                        "commit classification",
                        event_label,
                        "ambiguous merge parent evidence",
                        f"Commit {sha[:8]} in {path} lacks valid parent "
                        "identifiers, so whether it is a generated merge result "
                        "cannot be verified; it was not reported.",
                    )
                    continue
                valid_entries.append((sha, entry, len(raw_parents) >= 2))

            record_valid_entries(pid, event_label, branch, push, valid_entries)
            if transport.terminal_error is not None:
                break
            reverse_state, reverse_detail = read_reverse_range(pid, after, before)
            if reverse_state == "error":
                add_gap(
                    "push evidence",
                    event_label,
                    "unverified push range",
                    "Could not verify whether this push rewrote history through "
                    f"the reverse revision range ({reverse_detail}). Merge "
                    "request membership is not treated as proof of push "
                    "membership.",
                )
            elif reverse_state == "rewrite":
                advisories.record_history_rewrite(path, branch)
            if transport.terminal_error is not None:
                break

        # 4. Deduplicate by exact full commit identifier across the instance.
        priority = {"target": 0, "ordinary": 1, "source": 2}
        by_sha = {}
        for occurrence in occurrences:
            by_sha.setdefault(occurrence["sha"], []).append(occurrence)

        provisional = []
        for sha, group in by_sha.items():
            earliest = min(item["timestamp"] for item in group)
            representative = min(
                group,
                key=lambda item: (
                    priority.get(item["source"], 1),
                    item["repo_name"].lower(),
                    item["branch"],
                    str(item["project_id"]),
                    item["web_url"],
                    sha.lower(),
                ),
            )
            provisional.append(
                {
                    "sha": sha,
                    "short_sha": representative["short_sha"],
                    "repo_name": representative["repo_name"],
                    "branch": representative["branch"],
                    "date": earliest.astimezone(datetime.timezone.utc).strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                    "url": representative["web_url"],
                    "message": representative["message"],
                    "diff": "",
                    "detail": DETAIL_NOT_REQUESTED if not fetch_diffs else "pending",
                    "project_id": representative["project_id"],
                    "_earliest": earliest,
                    "_source": representative["source"],
                }
            )
        provisional.sort(key=lambda row: (row["repo_name"], row["date"], row["sha"]))

        diff_cache = {}

        def public_row(record):
            return {
                key: value for key, value in record.items() if not key.startswith("_")
            }

        # 5. Content deduplication after qualification and exact-ID dedup.
        if len(provisional) >= 2:
            kept_rows = []
            comparable_groups = {}

            def record_dedup_gap(record, detail):
                scope = (
                    f"{record['repo_name']}@{record['branch']} "
                    f"commit {record['sha'][:8]}"
                )
                add_gap(
                    "content deduplication",
                    scope,
                    "unverified commit diff",
                    "Could not verify commit content for deduplication "
                    f"({detail}); the commit was omitted from this report.",
                )

            for record in provisional:
                cache_key = (record["project_id"], record["sha"].lower())
                if transport.terminal_error is not None:
                    record_dedup_gap(
                        record,
                        "a terminal throttling stop ended request collection "
                        "before the commit diff could be verified",
                    )
                    continue
                if cache_key not in diff_cache:
                    try:
                        entries = transport.get_paginated(
                            f"/api/v4/projects/{record['project_id']}/repository/"
                            f"commits/{record['sha']}/diff",
                            params={"per_page": 100},
                            context=(
                                f"diff for commit {record['sha']} in "
                                f"{record['repo_name']}"
                            ),
                        )
                    except GitLabTransportError as error:
                        record_dedup_gap(record, str(error))
                        continue
                    diff_cache[cache_key] = entries
                entries = diff_cache[cache_key]
                try:
                    classification = classify_diff_payload(entries)
                except InvalidDiffPayload as error:
                    record_dedup_gap(record, str(error))
                    continue
                if classification.comparable:
                    comparable_groups.setdefault(classification.fingerprint, []).append(
                        record
                    )
                else:
                    if classification.advisory_eligible:
                        advisories.record_non_comparable_commit(
                            record["repo_name"], record["branch"], record["sha"]
                        )
                    kept_rows.append(record)

            rows = [public_row(record) for record in kept_rows]
            for group in comparable_groups.values():
                representative = min(
                    group,
                    key=lambda item: (
                        priority.get(item["_source"], 1),
                        item["repo_name"].lower(),
                        item["branch"],
                        str(item["project_id"]),
                        item["url"],
                        item["sha"].lower(),
                    ),
                )
                earliest = min(item["_earliest"] for item in group)
                row = public_row(representative)
                row["date"] = earliest.astimezone(datetime.timezone.utc).strftime(
                    "%Y-%m-%d %H:%M"
                )
                if len(group) > 1:
                    advisories.record_content_duplicate(
                        row["repo_name"], row["branch"], len(group) - 1
                    )
                rows.append(row)
            rows.sort(key=lambda row: (row["repo_name"], row["date"], row["sha"]))
        else:
            rows = [public_row(record) for record in provisional]

        if transport.terminal_error is not None:
            add_gap(
                "request limit",
                instance_url,
                "terminal throttling stop",
                "No further GitLab requests were issued for this run after a "
                f"terminal throttle or unhonorably delayed retry: "
                f"{transport.terminal_error}",
            )

        status = STATUS_INCOMPLETE if gaps else STATUS_COMPLETE

        # 6. Optional details strictly after commit coverage is determined.
        detail_state = DETAIL_NOT_REQUESTED
        if fetch_diffs:
            detail_state = DETAIL_AVAILABLE
            for index, row in enumerate(rows):
                cache_key = (row["project_id"], row["sha"].lower())
                if cache_key in diff_cache:
                    row["diff"] = format_diff(diff_cache[cache_key])
                    row["detail"] = DETAIL_AVAILABLE
                    continue
                if transport.terminal_error is not None:
                    for remaining in rows[index:]:
                        remaining["diff"] = ""
                        remaining["detail"] = DETAIL_UNAVAILABLE
                    detail_state = DETAIL_UNAVAILABLE
                    break
                try:
                    diff_entries = transport.get_paginated(
                        f"/api/v4/projects/{row['project_id']}/repository/commits/"
                        f"{row['sha']}/diff",
                        params={"per_page": 100},
                        context=(
                            f"diff for commit {row['sha']} in " f"{row['repo_name']}"
                        ),
                    )
                    diff_cache[cache_key] = diff_entries
                    row["diff"] = format_diff(diff_entries)
                    row["detail"] = DETAIL_AVAILABLE
                except GitLabTransportError as error:
                    row["diff"] = ""
                    row["detail"] = DETAIL_UNAVAILABLE
                    detail_state = DETAIL_UNAVAILABLE
                    print(
                        f"WARNING: Optional diff unavailable for commit "
                        f"{row['sha']} in "
                        f"{redact_secret_text(row['repo_name'], token)}: "
                        f"{redact_secret_text(error, token)}",
                        file=sys.stderr,
                    )
                    if transport.terminal_error is not None:
                        for remaining in rows[index + 1 :]:
                            remaining["diff"] = ""
                            remaining["detail"] = DETAIL_UNAVAILABLE
                        break

        scope_pairs = sorted(
            f"{projects[pid]['path']}@{branch}"
            for pid in included_pids
            for branch in discovered_branches.get(pid, set())
        )
        included_projects = sorted(projects[pid]["path"] for pid in included_pids)
        result = {
            "status": status,
            "commits": rows,
            "gaps": gaps,
            "advisories": advisories.records(),
            "detail": detail_state,
            "period": {
                "start": period.start_date.isoformat(),
                "end": period.end_label,
                "start_at": period.start_at.isoformat(),
                "end_at": (
                    period.end_at.isoformat() if period.end_at is not None else None
                ),
                "cutoff": (
                    period.end_at.isoformat()
                    if period.end_at is not None
                    else period.cutoff.isoformat()
                ),
            },
            "scope": {
                "instance": instance_url,
                "account": user_email,
                "authors": accepted_authors,
                "aliases": clean_aliases,
                "excludes": exclude_prefixes,
                "projects": included_projects,
                "pairs": scope_pairs,
            },
        }
        return result

    @staticmethod
    def _commit_url(instance_url, project, sha, commit):
        url = commit.get("web_url")
        if isinstance(url, str) and url.strip():
            return url.strip()
        return f"{instance_url}/{project['path']}/-/commit/{urllib.parse.quote(sha)}"


class KuperOutput:
    """Output concerns for rendering report and console display."""

    _SLOT_PATTERN = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")

    def __init__(self, template_dir=None):
        default_dir = Path(__file__).resolve().parent / "templates"
        self.template_dir = Path(template_dir) if template_dir else default_dir

    @classmethod
    def _fill_slots(cls, template, values):
        """Substitute recognized template slots once, in a single pass."""

        def replace(match):
            key = match.group(1)
            if key in values:
                return values[key]
            return match.group(0)

        return cls._SLOT_PATTERN.sub(replace, template)

    def generate_report(
        self,
        commits,
        report_title,
        output_filename="commits_report.html",
        report_meta=None,
        secret=None,
    ):
        """Generate an HTML report from commits."""
        try:
            with open(
                self.template_dir / "template.html", "r", encoding="utf-8"
            ) as main_file:
                main_template = main_file.read()
            with open(
                self.template_dir / "commit_template.html", "r", encoding="utf-8"
            ) as commit_file:
                commit_template = commit_file.read()
        except (OSError, UnicodeError) as error:
            message = _report_failure_message("read report templates", error, secret)
            raise KuperReportError(message) from None

        blocks = []
        last_repo = None
        for commit in commits:
            if commit["repo_name"] != last_repo:
                if last_repo:
                    blocks.append("</div>")
                repo_name = html.escape(
                    redact_secret_text(str(commit["repo_name"]), secret), quote=True
                )
                blocks.append(f"<h2>{repo_name}</h2><div class='repo-block'>")
                last_repo = commit["repo_name"]

            parsed_url = urllib.parse.urlparse(str(commit["url"]))
            commit_url = str(commit["url"])
            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                commit_url = "#"

            detail = commit.get("detail", DETAIL_NOT_REQUESTED)
            detail_labels = {
                DETAIL_NOT_REQUESTED: "Diff omitted (report not requested).",
                DETAIL_AVAILABLE: "Optional diff available in details.",
                DETAIL_UNAVAILABLE: "Optional diff unavailable for this commit.",
            }
            detail_bodies = {
                DETAIL_NOT_REQUESTED: "Diff omitted (report not requested).",
                DETAIL_AVAILABLE: str(commit.get("diff") or "No diff returned."),
                DETAIL_UNAVAILABLE: "Optional diff unavailable for this commit.",
            }
            commit_html = self._fill_slots(
                commit_template,
                {
                    "commit_url": html.escape(
                        redact_secret_text(commit_url, secret), quote=True
                    ),
                    "commit_message": html.escape(
                        redact_secret_text(
                            str(commit["message"]).split("\n")[0], secret
                        ),
                        quote=True,
                    ),
                    "diff": html.escape(
                        redact_secret_text(
                            str(commit.get("diff") or "Diff not available."), secret
                        )
                    ),
                    "diff_body": html.escape(
                        redact_secret_text(
                            detail_bodies.get(
                                detail,
                                str(commit.get("diff") or "Diff not available."),
                            ),
                            secret,
                        )
                    ),
                    "sha": html.escape(
                        redact_secret_text(str(commit["short_sha"]), secret),
                        quote=True,
                    ),
                    "branch": html.escape(
                        redact_secret_text(str(commit["branch"]), secret),
                        quote=True,
                    ),
                    "date": html.escape(
                        redact_secret_text(str(commit["date"]), secret), quote=True
                    ),
                    "detail": html.escape(
                        redact_secret_text(
                            detail_labels.get(detail, str(detail)), secret
                        )
                    ),
                },
            )
            blocks.append(commit_html)

        if last_repo:
            blocks.append("</div>")

        meta = {
            "report_status": "",
            "report_status_class": "",
            "report_period": "",
            "report_period_exact": "",
            "report_generated": "",
            "report_account": "",
            "report_instance": "",
            "report_detail": "",
            "report_zero": "",
            "report_advisory_lines": "",
            "report_gaps": "",
        }
        meta.update(report_meta or {})
        meta.pop("report_scope", None)
        if "report_status_class" not in (report_meta or {}):
            meta["report_status_class"] = (
                "alert" if meta.get("report_status") == "incomplete" else "ok"
            )
        controls_html = ""
        if commits:
            controls_html = (
                '  <div class="controls">\n'
                '    <button id="expand-all" type="button">Expand all</button>\n'
                '    <button id="collapse-all" type="button">Collapse all</button>\n'
                "  </div>"
            )
        gaps_alert_html = ""
        if meta.get("report_status_class") == "alert":
            gap_lines = [
                line.strip()
                for line in str(meta.get("report_gaps") or "").splitlines()
                if line.strip()
            ]
            gap_items = "\n".join(
                "      <li>{}</li>".format(
                    html.escape(redact_secret_text(line, secret), quote=True)
                )
                for line in gap_lines
            )
            gaps_alert_html = (
                '  <section class="coverage-alert" role="alert">\n'
                "    <h2>Coverage gaps:</h2>\n"
                + (f"    <ul>\n{gap_items}\n    </ul>\n" if gap_lines else "")
                + "  </section>"
            )
        advisory_lines = [
            line.strip()
            for line in str(meta.get("report_advisory_lines") or "").splitlines()
            if line.strip()
        ]
        advisories_html = ""
        if advisory_lines:
            advisory_items = "\n".join(
                "      <li>{}</li>".format(
                    html.escape(redact_secret_text(line, secret), quote=True)
                )
                for line in advisory_lines
            )
            advisories_html = (
                '  <section class="advisory-section" aria-label="Advisories">\n'
                "    <h2>Advisories</h2>\n"
                f"    <ul>\n{advisory_items}\n    </ul>\n"
                "  </section>"
            )
        values = {
            "report_title": html.escape(
                redact_secret_text(report_title, secret), quote=True
            ),
            "commits": "\n".join(blocks),
            "report_controls": controls_html,
            "report_gaps_alert": gaps_alert_html,
            "report_advisories": advisories_html,
        }
        for key, value in meta.items():
            if key not in values:
                values[key] = html.escape(redact_secret_text(value, secret), quote=True)
        final_report = self._fill_slots(main_template, values)
        if _report_contains_secret(final_report, secret):
            message = _safe_config_message(
                _report_conflict_bodies(),
                [secret],
                prefixes=_REPORT_ERROR_PREFIXES,
            )
            raise KuperReportError("" if message is None else message)
        output_path = Path(output_filename).resolve()
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=output_path.parent,
                prefix=f".{output_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as out_file:
                temporary_path = Path(out_file.name)
                out_file.write(final_report)
                out_file.flush()
                os.fsync(out_file.fileno())
            os.replace(temporary_path, output_path)
        except (OSError, UnicodeError) as error:
            if temporary_path:
                temporary_path.unlink(missing_ok=True)
            message = _report_failure_message("write report", error, secret)
            raise KuperReportError(message) from None

        return output_path

    def print_console_output(self, commits, fetch_diffs=False):
        """Print commits to console."""
        last_repo = None
        for commit in commits:
            if commit["repo_name"] != last_repo:
                print(f"\n===> REPOSITORY: {commit['repo_name']}")
                last_repo = commit["repo_name"]
            if fetch_diffs:
                print(commit["url"])
            else:
                message = commit["message"].splitlines()[0] if commit["message"] else ""
                print(
                    f"{commit['date']}  |  {commit['short_sha']}  |  "
                    f"{commit['branch']}  |  {commit['url']}  |  '{message}'"
                )
