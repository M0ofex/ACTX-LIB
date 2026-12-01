"""
ACTX — Async HTTP client with retry, rate-limiting, and realistic headers.

Wraps :mod:`httpx` (async) so every provider gets automatic retries with
exponential backoff, concurrency throttling, and browser-like request
headers out of the box. Compatible with Python 3.14.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

import httpx

logger = logging.getLogger("actx.http")

# ---------------------------------------------------------------------------
# Default browser-like headers
# ---------------------------------------------------------------------------
_DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36 (ACTX-LIB/1.0; contact@actx.local)"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
}


class AsyncHTTPClient:
    """
    Shared async HTTP client used by all providers.

    Parameters
    ----------
    max_concurrent : int
        Maximum number of simultaneous outbound requests.
    timeout : float
        Per-request timeout in seconds.
    max_retries : int
        How many times to retry a failed request.
    base_backoff : float
        Base delay (seconds) for exponential backoff.
    """

    def __init__(
        self,
        max_concurrent: int = 5,
        timeout: float = 12.0,
        max_retries: int = 3,
        base_backoff: float = 0.5,
        cf_worker_url: str | None = None,
    ) -> None:
        self._max_concurrent = max_concurrent
        self._timeout = httpx.Timeout(timeout, connect=5.0)
        self._max_retries = max_retries
        self._base_backoff = base_backoff
        self._cf_worker_url = cf_worker_url.strip().rstrip("/") if cf_worker_url and cf_worker_url.strip() else None
        self._client: httpx.AsyncClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._semaphore: asyncio.Semaphore | None = None

    @property
    def cf_worker_url(self) -> str | None:
        """Configured Cloudflare Worker URL, if any."""
        return self._cf_worker_url

    @cf_worker_url.setter
    def cf_worker_url(self, value: str | None) -> None:
        self._cf_worker_url = value.strip().rstrip("/") if value and value.strip() else None

    @property
    def has_worker(self) -> bool:
        """Whether a Cloudflare Worker is configured for edge scraping."""
        return bool(self._cf_worker_url)

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._semaphore is None or getattr(self, "_sem_loop", None) is not loop:
            self._sem_loop = loop
            self._semaphore = asyncio.Semaphore(self._max_concurrent)
        return self._semaphore

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def _ensure_session(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if (
            self._client is None
            or self._client.is_closed
            or self._loop is not loop
        ):
            self._loop = loop
            self._client = httpx.AsyncClient(
                headers=_DEFAULT_HEADERS,
                timeout=self._timeout,
                follow_redirects=True,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._client

    async def close(self) -> None:
        """Close the underlying HTTP client session."""
        if self._client and not self._client.is_closed:
            try:
                await self._client.aclose()
            except Exception:
                pass
            finally:
                self._client = None


    # ------------------------------------------------------------------
    # Core request method
    # ------------------------------------------------------------------

    async def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        return_text: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any] | str | None:
        """
        Perform a GET request with retry and rate-limiting.

        Returns parsed JSON (default) or raw text (``return_text=True``).
        Returns ``None`` on permanent failure.
        """
        client = await self._ensure_session()
        sem = self._get_semaphore()
        merged_headers = {**_DEFAULT_HEADERS, **(headers or {})}
        req_timeout = httpx.Timeout(timeout, connect=4.0) if timeout else self._timeout

        for attempt in range(1, self._max_retries + 1):
            async with sem:
                try:
                    resp = await client.get(
                        url, params=params, headers=merged_headers, timeout=req_timeout
                    )

                    if resp.status_code == 200:
                        if return_text:
                            return resp.text
                        try:
                            return resp.json()
                        except Exception:
                            return resp.text

                    if resp.status_code in (429, 503):
                        delay = self._base_backoff * (2 ** attempt) + random.uniform(0, 0.5)
                        logger.warning(
                            "HTTP %s from %s — retrying in %.1fs (attempt %d/%d)",
                            resp.status_code, url, delay, attempt, self._max_retries,
                        )
                        await asyncio.sleep(delay)
                        continue

                    if resp.status_code == 403:
                        logger.warning("HTTP 403 Forbidden: %s", url)
                        return None

                    logger.warning("HTTP %s from %s", resp.status_code, url)
                    return None

                except httpx.TimeoutException:
                    logger.warning(
                        "Timeout for %s (attempt %d/%d)",
                        url, attempt, self._max_retries,
                    )
                except httpx.HTTPError as exc:
                    logger.warning(
                        "Client error for %s: %s (attempt %d/%d)",
                        url, exc, attempt, self._max_retries,
                    )

            # Backoff before retry
            if attempt < self._max_retries:
                delay = self._base_backoff * (2 ** attempt) + random.uniform(0, 0.3)
                await asyncio.sleep(delay)

        logger.error("All %d attempts failed for %s", self._max_retries, url)
        return None

    # ------------------------------------------------------------------
    # Convenience
    # ------------------------------------------------------------------

    async def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any] | list[Any] | None:
        """Shorthand: GET → parsed JSON (dict or list)."""
        result = await self.get(url, params=params, headers=headers, return_text=False, timeout=timeout)
        if isinstance(result, (dict, list)):
            return result
        return None

    async def get_text(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> str | None:
        """Shorthand: GET → raw text."""
        result = await self.get(url, params=params, headers=headers, return_text=True, timeout=timeout)
        if isinstance(result, str):
            return result
        return None

    # ------------------------------------------------------------------
    # Cloudflare Worker Edge Scraping & Failover
    # ------------------------------------------------------------------

    async def get_worker(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any] | None:
        """
        Route request to the Cloudflare Worker edge scraper.

        If the worker is not configured, or if the worker returns a 5xx error,
        times out, or encounters a network error, this method returns ``None``
        seamlessly so callers can fall over to local scrapers.
        """
        if not self._cf_worker_url:
            return None

        clean_endpoint = endpoint.lstrip("/")
        worker_url = f"{self._cf_worker_url}/{clean_endpoint}"
        client = await self._ensure_session()
        merged_headers = {**_DEFAULT_HEADERS, **(headers or {})}
        req_timeout = httpx.Timeout(timeout, connect=3.0) if timeout else self._timeout

        try:
            resp = await client.get(
                worker_url,
                params=params,
                headers=merged_headers,
                timeout=req_timeout,
            )

            cache_status = resp.headers.get("X-Cache-Status", "UNKNOWN")

            if resp.status_code == 200:
                logger.info(
                    "Worker edge request succeeded: %s [Cache: %s]",
                    worker_url,
                    cache_status,
                )
                try:
                    data = resp.json()
                    if isinstance(data, dict):
                        data["_cache_status"] = cache_status
                        return data
                    return None
                except Exception as exc:
                    logger.warning("Worker response JSON parse error for %s: %s", worker_url, exc)
                    return None

            if resp.status_code in (404, 400):
                logger.debug("Worker returned HTTP %s for %s", resp.status_code, worker_url)
                return None

            if resp.status_code >= 500:
                logger.warning(
                    "Worker returned HTTP %s for %s — seamlessly failing over to local scraper",
                    resp.status_code,
                    worker_url,
                )
                return None

            logger.warning("Worker returned unexpected HTTP %s for %s", resp.status_code, worker_url)
            return None

        except httpx.TimeoutException:
            logger.warning(
                "Worker timeout for %s — seamlessly failing over to local scraper",
                worker_url,
            )
            return None
        except httpx.NetworkError as exc:
            logger.warning(
                "Worker network error for %s (%s) — seamlessly failing over to local scraper",
                worker_url,
                exc,
            )
            return None
        except Exception as exc:
            logger.warning(
                "Worker error for %s (%s) — seamlessly failing over to local scraper",
                worker_url,
                exc,
            )
            return None
