"""
ACTX — Configuration and mode detection.

Centralizes all tuneable settings (timeouts, cache strategy, etc.) and
determines whether the library runs in **Zero-Key Mode** or **Enhanced
Mode** based on whether a TMDB API key was provided.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum


class OperationMode(str, Enum):
    """Active operation mode of the ACTX engine."""
    ZERO_KEY = "zero_key"     # Scraping-only — no API keys needed
    ENHANCED = "enhanced"     # TMDB API + scraping for gaps


@dataclass
class ACTXConfig:
    """
    Immutable configuration for a single ACTX session.

    Attributes
    ----------
    tmdb_api_key : str or None
        If provided, the engine switches to Enhanced Mode.
    cache_strategy : str
        One of ``"memory"``, ``"file"``, ``"both"``, ``"none"``.
    cache_ttl : int
        Seconds before a cached entry expires (default 3600 = 1 h).
    cache_dir : str or None
        Custom directory for file cache (default ``~/.actx/cache``).
    http_timeout : float
        Per-request timeout in seconds.
    http_max_concurrent : int
        Maximum number of simultaneous outbound requests.
    http_max_retries : int
        Number of retry attempts for each request.
    """
    tmdb_api_key: str | None = None
    cf_worker_url: str | None = None
    cache_strategy: str = "both"
    cache_ttl: int = 3600
    cache_dir: str | None = None
    http_timeout: float = 12.0
    http_max_concurrent: int = 5
    http_max_retries: int = 3

    def __post_init__(self) -> None:
        if self.tmdb_api_key is None:
            val = os.getenv("TMDB_API_KEY")
            if val and val.strip():
                self.tmdb_api_key = val.strip()
            else:
                self.tmdb_api_key = None
        elif isinstance(self.tmdb_api_key, str) and not self.tmdb_api_key.strip():
            self.tmdb_api_key = None

        if self.cf_worker_url is None:
            cf_val = os.getenv("CF_WORKER_URL")
            if cf_val and cf_val.strip():
                self.cf_worker_url = cf_val.strip().rstrip("/")
            else:
                self.cf_worker_url = None
        elif isinstance(self.cf_worker_url, str):
            clean_url = self.cf_worker_url.strip().rstrip("/")
            self.cf_worker_url = clean_url if clean_url else None

    @property
    def mode(self) -> OperationMode:
        """Derive the operating mode from the configuration."""
        if self.tmdb_api_key:
            return OperationMode.ENHANCED
        return OperationMode.ZERO_KEY
