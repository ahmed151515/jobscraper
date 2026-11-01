"""Keyword matching. Pure functions; no database or network access."""

from __future__ import annotations

import re

from .hashing import matchable_text

_ARABIC = "Arabic"


def keyword_patterns(keywords: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    patterns: list[tuple[str, re.Pattern[str]]] = []
    seen: set[str] = set()
    for keyword in keywords:
        normalized = matchable_text(keyword)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        # \b is unreliable at non-word edges, so use explicit lookarounds.
        pattern = re.compile(
            rf"(?<!\w){re.escape(normalized)}(?!\w)",
            re.IGNORECASE | re.UNICODE,
        )
        patterns.append((keyword.strip(), pattern))
    return patterns


def match_keywords(text: str, keywords: list[str]) -> tuple[bool, str]:
    """Return (matched, reason) using include-only, any-match semantics."""
    haystack = matchable_text(text)
    if not haystack:
        return False, "no include keyword matched"
    hits: list[str] = []
    for original, pattern in keyword_patterns(keywords):
        if pattern.search(haystack):
            hits.append(original)
    if hits:
        return True, "matched: " + ", ".join(hits)
    return False, "no include keyword matched"
