"""Text helpers: character counting and per-platform formatting."""
from __future__ import annotations

import re

URL_RE = re.compile(r"https?://[^\s<>\"]+")
HASHTAG_RE = re.compile(r"(?:^|(?<=\s))#([^\d\s#][^\s#]*)")
TRAILING_PUNCT = ".,;:!?)]}'\""

# twitter-text v3: these code point ranges weigh 1, everything else (CJK, emoji...) weighs 2.
_X_LIGHT = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
X_URL_LENGTH = 23  # every link counts as 23 characters on X


def _trim(s: str) -> str:
    return s.rstrip(TRAILING_PUNCT)


def x_length(text: str) -> int:
    """Approximate X character count (links = 23, wide characters = 2)."""
    total = 0
    pos = 0
    for m in URL_RE.finditer(text):
        url = _trim(m.group())
        total += _x_weight(text[pos : m.start()]) + X_URL_LENGTH
        pos = m.start() + len(url)
    return total + _x_weight(text[pos:])


def _x_weight(s: str) -> int:
    return sum(1 if any(lo <= ord(c) <= hi for lo, hi in _X_LIGHT) else 2 for c in s)


def bluesky_facets(text: str) -> list[dict]:
    """Bluesky needs links and hashtags marked up by UTF-8 byte offsets to make them clickable."""

    def span(start: int, end: int) -> dict:
        return {
            "byteStart": len(text[:start].encode("utf-8")),
            "byteEnd": len(text[:end].encode("utf-8")),
        }

    facets = []
    for m in URL_RE.finditer(text):
        url = _trim(m.group())
        facets.append(
            {
                "index": span(m.start(), m.start() + len(url)),
                "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}],
            }
        )
    for m in HASHTAG_RE.finditer(text):
        tag = _trim(m.group(1))
        if not tag or len(tag) > 64:
            continue
        start = m.start(1) - 1  # include the '#'
        facets.append(
            {
                "index": span(start, start + 1 + len(tag)),
                "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": tag}],
            }
        )
    return facets


# LinkedIn's "little text" format treats these as markup; unescaped, they can cut a post short.
# '#' is left alone so hashtags stay clickable.
_LINKEDIN_RESERVED = re.compile(r"([\\|{}@\[\]()<>*_~])")


def linkedin_escape(text: str) -> str:
    return _LINKEDIN_RESERVED.sub(r"\\\1", text)


def hashtag_count(text: str) -> int:
    return len(HASHTAG_RE.findall(text))
