"""Pure, standard-library content normalization for commit diffs."""

import hashlib
import json
import re
from dataclasses import dataclass

_HUNK_HEADER = re.compile(r"^@@ .* @@")
_BINARY_NOTICE = re.compile(r"^Binary files .+ differ$")


class InvalidDiffPayload(ValueError):
    """A fetched diff payload has an unusable entry structure."""


@dataclass(frozen=True)
class DiffClassification:
    """Result of classifying one complete commit diff payload."""

    comparable: bool
    kind: object
    advisory_eligible: bool
    fingerprint: object


def normalize_diff_text(text):
    """Convert CRLF and strip hunk coordinate headers, preserving all else."""
    normalized = str(text).replace("\r\n", "\n")
    lines = normalized.split("\n")
    kept = [line for line in lines if not _HUNK_HEADER.match(line)]
    return "\n".join(kept)


def _validate_entry(entry):
    if not isinstance(entry, dict):
        raise InvalidDiffPayload("diff entry is not an object")
    old_path = entry.get("old_path")
    new_path = entry.get("new_path")
    if not isinstance(old_path, str) or not isinstance(new_path, str):
        raise InvalidDiffPayload("diff entry has an invalid path field")
    for field in ("a_mode", "b_mode"):
        value = entry.get(field)
        if value is not None and not isinstance(value, str):
            raise InvalidDiffPayload("diff entry has an invalid mode field")
    for field in (
        "new_file",
        "deleted_file",
        "renamed_file",
        "too_large",
        "collapsed",
    ):
        value = entry.get(field)
        if value is not None and not isinstance(value, bool):
            raise InvalidDiffPayload("diff entry has an invalid flag field")
    diff_text = entry.get("diff")
    if diff_text is not None and not isinstance(diff_text, str):
        raise InvalidDiffPayload("diff entry has an invalid diff text field")
    return entry


def _canonical_entry(entry):
    diff_text = entry.get("diff")
    if diff_text is None:
        diff_text = ""
    return {
        "a_mode": entry.get("a_mode"),
        "b_mode": entry.get("b_mode"),
        "deleted_file": bool(entry.get("deleted_file")),
        "diff": normalize_diff_text(diff_text),
        "new_file": bool(entry.get("new_file")),
        "new_path": entry.get("new_path"),
        "old_path": entry.get("old_path"),
        "renamed_file": bool(entry.get("renamed_file")),
    }


def _encoded_entry(entry):
    return json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _canonical_entries(entries):
    if not isinstance(entries, (list, tuple)):
        raise InvalidDiffPayload("diff payload is not a list of entries")
    canonical = [_canonical_entry(_validate_entry(entry)) for entry in entries]
    canonical.sort(
        key=lambda entry: (
            entry["old_path"],
            entry["new_path"],
            entry["new_file"],
            entry["deleted_file"],
            entry["renamed_file"],
            _encoded_entry(entry),
        )
    )
    return canonical


def canonical_fingerprint(entries):
    """Return a deterministic SHA-256 digest for a comparable diff payload."""
    canonical = _canonical_entries(entries)
    serialized = json.dumps(
        canonical, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _entry_is_metadata_only(entry):
    return bool(
        entry.get("new_file")
        or entry.get("deleted_file")
        or entry.get("renamed_file")
        or entry.get("a_mode") != entry.get("b_mode")
    )


def _classify_non_comparable_entry(entry):
    diff_text = entry.get("diff")
    if diff_text is None:
        diff_text = ""
    raw_text = diff_text.replace("\r\n", "\n")
    raw_lines = raw_text.split("\n")
    normalized_text = normalize_diff_text(raw_text)
    if not normalized_text.strip():
        if _entry_is_metadata_only(entry):
            return None
        return "missing_diff"
    has_hunks = any(_HUNK_HEADER.match(line) for line in raw_lines)
    has_content_lines = any(
        (line.startswith("+") and not line.startswith("+++"))
        or (line.startswith("-") and not line.startswith("---"))
        for line in raw_lines
    )
    has_binary_notice = any(_BINARY_NOTICE.match(line.strip()) for line in raw_lines)
    if has_binary_notice and not has_hunks and not has_content_lines:
        return "binary"
    return None


def classify_diff_payload(entries):
    """Classify a fetched diff payload as comparable or non-comparable."""
    if not isinstance(entries, (list, tuple)):
        raise InvalidDiffPayload("diff payload is not a list of entries")
    if not entries:
        return DiffClassification(
            comparable=False,
            kind="empty_list",
            advisory_eligible=False,
            fingerprint=None,
        )
    validated = [_validate_entry(entry) for entry in entries]
    for entry in validated:
        if entry.get("too_large") is True or entry.get("collapsed") is True:
            return DiffClassification(
                comparable=False,
                kind="flagged",
                advisory_eligible=True,
                fingerprint=None,
            )
    for entry in validated:
        non_comparable_kind = _classify_non_comparable_entry(entry)
        if non_comparable_kind is not None:
            return DiffClassification(
                comparable=False,
                kind=non_comparable_kind,
                advisory_eligible=True,
                fingerprint=None,
            )
    return DiffClassification(
        comparable=True,
        kind=None,
        advisory_eligible=False,
        fingerprint=canonical_fingerprint(entries),
    )
