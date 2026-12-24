"""Deterministic credential redaction policy shared by KUPer output surfaces."""

NAMED_MARKERS = (
    "***",
    "[REDACTED]",
    "REDACTED",
    "###",
    "HIDDEN",
    "MASKED",
    "xxxx",
    "____",
    "%%%%",
)

PRIVATE_USE_START = 0xE000
PRIVATE_USE_END = 0xF900


def is_redactable_secret(secret):
    """Return whether *secret* is a nonblank string eligible for redaction."""
    return isinstance(secret, str) and bool(secret.strip())


def ordered_secrets(secrets):
    """Return unique eligible secrets, longest first with discovery-order ties."""
    ordered = []
    for secret in secrets or ():
        if is_redactable_secret(secret) and secret not in ordered:
            ordered.append(secret)
    return sorted(ordered, key=lambda value: (-len(value), ordered.index(value)))


def marker_candidates(secrets):
    """Yield eligible replacement markers for *secrets* in required order."""
    active = ordered_secrets(secrets)
    if not active:
        return
    any_star = any("*" in secret for secret in active)
    for marker in NAMED_MARKERS:
        if marker == "***" and any_star:
            continue
        if any(secret in marker for secret in active):
            continue
        yield marker
    for code in range(PRIVATE_USE_START, PRIVATE_USE_END):
        symbol = chr(code)
        if any(symbol in secret for secret in active):
            continue
        yield symbol * 3


def choose_marker(secrets, accepts=None):
    """Return the first eligible marker accepted by *accepts*, else ``None``."""
    if not ordered_secrets(secrets):
        return None
    for marker in marker_candidates(secrets):
        if accepts is None or accepts(marker):
            return marker
    return None


def redact_text(text, secrets, accepts=None):
    """Redact every eligible secret in *text* and verify the completed result.

    Returns the verified text on success, including the unchanged text when no
    eligible secret is active. Returns ``None`` on exhaustion so callers can
    withhold unsafe output instead of using an unchecked replacement. When
    *accepts* is supplied, each proposed replacement must also satisfy
    ``accepts(marker, proposed)``; the next eligible marker in the required
    order is tried so context-sensitive callers can reject a marker whose
    joins would recreate a protected value.
    """
    value = text if isinstance(text, str) else str(text)
    active = ordered_secrets(secrets)
    if not active:
        return value
    result = value
    for secret in active:
        if secret not in result:
            continue
        replacement = None
        for marker in marker_candidates(active):
            proposed = result.replace(secret, marker)
            if secret in proposed:
                continue
            if any(other in proposed and other not in result for other in active):
                continue
            if accepts is not None and not accepts(marker, proposed):
                continue
            replacement = proposed
            break
        if replacement is None:
            return None
        result = replacement
    return result
