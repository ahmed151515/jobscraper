"""Text normalization, Post hashing, and keyword-safe URL stripping."""

from __future__ import annotations

import hashlib
import re
import unicodedata

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_TATWEEL_RE = re.compile("\u0640")
_ARABIC_DIACRITICS_RE = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_ARABIC_MAP = str.maketrans(
    {
        "\u0623": "\u0627",  # أ
        "\u0625": "\u0627",  # إ
        "\u0622": "\u0627",  # آ
        "\u0671": "\u0627",  # ٱ
        "\u0649": "\u064a",  # ى
        "\u0629": "\u0647",  # ة
    }
)


def normalize_text(text: str) -> str:
    """Normalize text for hashing and matching.

    NFKC, case folding, Arabic letter/teh-marbuta normalization, diacritic
    removal, and whitespace collapse. The original text is always displayed raw.
    """
    value = unicodedata.normalize("NFKC", text or "")
    value = _TATWEEL_RE.sub("", value)
    value = value.translate(_ARABIC_MAP)
    value = _ARABIC_DIACRITICS_RE.sub("", value)
    value = value.casefold()
    return " ".join(value.split())


def strip_urls(text: str) -> str:
    return _URL_RE.sub(" ", text or "")


def matchable_text(text: str) -> str:
    return normalize_text(strip_urls(text))


def post_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def filter_fingerprint(mode: str, keywords: list[str], ai_prompt: str) -> str:
    import json

    canonical = json.dumps(
        {
            "mode": mode,
            "keywords": sorted({k.strip() for k in keywords if k.strip()}),
            "prompt": (ai_prompt or "").strip(),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
