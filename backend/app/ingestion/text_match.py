"""Normalized and fuzzy text matching shared by citation checks and PDF highlighting."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher


_WHITESPACE_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Common PDF text corruption we can normalize away before comparing quotes.
_CHAR_TRANSLATIONS = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00ad": "",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb00": "ff",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
    }
)


def normalize_text(text: str) -> str:
    """Return a lowercase, whitespace-collapsed, unicode-normalized string."""
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.translate(_CHAR_TRANSLATIONS).lower()
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def tokenize(text: str) -> list[str]:
    """Tokenize normalized text into alphanumeric words for fuzzy comparison."""
    return _TOKEN_RE.findall(normalize_text(text))


def is_exact_quote(page_text: str, quote: str) -> bool:
    """True when the quote appears verbatim after normalization."""
    quote_norm = normalize_text(quote)
    return bool(quote_norm) and quote_norm in normalize_text(page_text)


def fuzzy_quote_score(page_text: str, quote: str) -> float:
    """Score how closely a quote matches any token window on a page.

    Returns 1.0 for an exact normalized match and a 0..1 ratio otherwise.
    The sliding window handles wrapped lines, hyphenation, and small OCR errors
    without matching a generic phrase elsewhere on a long page.
    """
    page_norm = normalize_text(page_text)
    quote_norm = normalize_text(quote)
    if not quote_norm:
        return 0.0
    if quote_norm in page_norm:
        return 1.0

    quote_tokens = tokenize(quote)
    page_tokens = tokenize(page_text)
    if len(quote_tokens) < 3 or len(page_tokens) < len(quote_tokens):
        return 0.0

    best = 0.0
    base_window = len(quote_tokens)
    for window_size in {max(3, base_window - 2), base_window, base_window + 2}:
        if window_size > len(page_tokens):
            continue
        step = max(1, window_size // 3)
        matcher = SequenceMatcher(None, autojunk=False)
        for start in range(0, len(page_tokens) - window_size + 1, step):
            candidate = page_tokens[start : start + window_size]
            matcher.set_seq2(candidate)
            matcher.set_seq1(quote_tokens)
            score = matcher.ratio()
            if score > best:
                best = score
                if best >= 0.995:
                    return 1.0

    # Ensure the final window is considered when the step does not land on it.
    if len(page_tokens) >= base_window:
        last = page_tokens[-base_window:]
        matcher = SequenceMatcher(None, quote_tokens, last, autojunk=False)
        best = max(best, matcher.ratio())
    return round(best, 4)
