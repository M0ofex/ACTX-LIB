"""
ACTX — Utility helpers.

Provides defensive normalization for dates, media overviews, runtimes,
and placeholder thumbnails across providers. Compatible with Python 3.14.
"""

from __future__ import annotations

import html
import re
from typing import Any

_MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

_EMPTY_INDICATORS = {"TBA", "TBD", "UNKNOWN", "N/A", "NONE", "NULL", "UNDEFINED"}


def normalize_air_date(raw: Any) -> str | None:
    """
    Defensively standardize arbitrary air date representations to 'YYYY-MM-DD'.

    Handles:
    - ISO strings: '2008-01-20'
    - Textual dates: 'January 20, 2008', '20 Jan 2008', 'Jan 20, 2008'
    - Embedded dates: 'January 20, 2008 ( 2008-01-20 )'
    - Year-only: '2008' -> '2008-01-01'
    - Missing / TBA: Returns None without raising exceptions.
    """
    if not raw or not isinstance(raw, (str, int)):
        return None

    cleaned = str(raw).strip()
    if not cleaned or cleaned.upper() in _EMPTY_INDICATORS:
        return None

    # 1. Look for explicit ISO YYYY-MM-DD pattern
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", cleaned)
    if m_iso:
        yr, mo, dy = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            return f"{yr:04d}-{mo:02d}-{dy:02d}"

    # 2. Textual: 'Month Day, Year' e.g. 'January 20, 2008'
    m_text = re.search(r"([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", cleaned)
    if m_text:
        mon_str, day_str, yr_str = m_text.group(1).lower(), m_text.group(2), m_text.group(3)
        if mon_str in _MONTH_MAP:
            return f"{int(yr_str):04d}-{_MONTH_MAP[mon_str]:02d}-{int(day_str):02d}"

    # 3. Textual: 'Day Month Year' e.g. '20 January 2008'
    m_dmy = re.search(r"(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})", cleaned)
    if m_dmy:
        day_str, mon_str, yr_str = m_dmy.group(1), m_dmy.group(2).lower(), m_dmy.group(3)
        if mon_str in _MONTH_MAP:
            return f"{int(yr_str):04d}-{_MONTH_MAP[mon_str]:02d}-{int(day_str):02d}"

    # 4. Year-only: '2008'
    m_yr = re.search(r"\b(19\d{2}|20\d{2})\b", cleaned)
    if m_yr:
        return f"{m_yr.group(1)}-01-01"

    return None


def clean_overview(raw: str | None) -> str | None:
    """
    Remove HTML tags and decode HTML entities from synopsis/overview text.
    """
    if not raw or not isinstance(raw, str):
        return None

    # Strip HTML tags
    cleaned = re.sub(r"<[^>]+>", " ", raw)
    # Unescape HTML entities
    cleaned = html.unescape(cleaned)
    # Collapse multiple whitespaces
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned or cleaned.upper() in _EMPTY_INDICATORS:
        return None
    return cleaned


def format_episode_thumbnail(
    url: str | None,
    season: int = 1,
    episode: int = 1,
    fallback: bool = True,
) -> str | None:
    """
    Return high-resolution thumbnail URL or generate fallback placeholder.
    """
    if url and isinstance(url, str) and url.strip().startswith("http"):
        return url.strip()

    if fallback:
        return (
            f"https://via.placeholder.com/640x360/1e293b/94a3b8"
            f"?text=S{int(season):02d}E{int(episode):02d}"
        )
    return None


def parse_runtime_minutes(raw: Any) -> int | None:
    """
    Parse runtime in minutes from various types and strings (e.g. 60, '58 min', '1h 20m').
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = int(raw)
        return val if val > 0 else None

    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        # Check '1h 30m' or '1h'
        h_match = re.search(r"(\d+)\s*h", cleaned)
        m_match = re.search(r"(\d+)\s*m", cleaned)
        if h_match or m_match:
            hours = int(h_match.group(1)) if h_match else 0
            minutes = int(m_match.group(1)) if m_match else 0
            total = hours * 60 + minutes
            return total if total > 0 else None

        # Check plain digits e.g. '60' or '60 min'
        d_match = re.search(r"(\d+)", cleaned)
        if d_match:
            val = int(d_match.group(1))
            return val if val > 0 else None

    return None
