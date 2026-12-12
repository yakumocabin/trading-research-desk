"""Remove credential-shaped text before sharing or persisting diagnostics."""
from __future__ import annotations

import re
from typing import TypeVar

Value = TypeVar("Value")

# Key prefixes count only at the start of a word, so "risk-free", "forward_pe" or "standard_deviation" in prompts,
# data tables and replies stay intact (they used to become "ri[已隐藏]", "forwa[已隐藏]").
_PREFIXED = re.compile(r"""(?x)
    (?i:["']?x-api-key["']?\s*[:=]\s*["']?[^\s,"';}]+)
    |(?i:bearer\s+[^\s,"';}]+)
    |(?<![A-Za-z0-9])(?i:sk-|rd_)[A-Za-z0-9_\-]+
""")
# Long random-looking runs: base62/base64url tokens that mix upper case, lower case and digits, or long hex strings.
_RANDOM = re.compile(r"""(?x)
    (?<![A-Za-z0-9_\-])(?=[A-Za-z0-9_\-]*[A-Z])(?=[A-Za-z0-9_\-]*[a-z])(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{32,}
    |(?<![A-Za-z0-9_\-])[0-9a-fA-F]{32,}(?![A-Za-z0-9_\-])
""")
def _random(m: re.Match) -> str:
    run = m.group(0)
    # A title-case slug such as Alphabet-Q3-2026-Earnings-Call also mixes cases and digits, but its parts are words,
    # numbers or short codes; a random token has a long part that mixes letters with digits. Hex is always redacted.
    if re.fullmatch(r"[0-9a-fA-F]+", run) or any(
            len(part) >= 10 and re.search(r"[A-Za-z]", part) and re.search(r"\d", part) for part in re.split(r"[-_]", run)):
        return "[已隐藏]"
    return run


def redact(value: Value) -> Value:
    """Scrub text recursively, retaining the shape of structured event data."""
    if isinstance(value, dict):
        return {k: "[已隐藏]" if str(k).lower() == "x-api-key" else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _RANDOM.sub(_random, _PREFIXED.sub("[已隐藏]", value))
    return value


def diagnostic(value: str | bytes, limit: int) -> str:
    text = value.decode("utf-8", "replace") if isinstance(value, bytes) else value
    return " ".join(redact(text).split())[-limit:]
