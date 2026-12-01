"""
ACTX — Abstract base class for all data providers.

Every provider (IMDb, Wikipedia, TMDB) inherits from :class:`BaseProvider`
and implements the same async interface so the :class:`~actx.resolver.DataResolver`
can call them interchangeably.
"""

from __future__ import annotations

import abc
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from actx.http import AsyncHTTPClient
    from actx.models.person import PersonResult
    from actx.models.media import MediaResult
    from actx.models.tv import TVSeries, Season


class BaseProvider(abc.ABC):
    """
    Contract that every ACTX data provider must satisfy.

    Subclasses are expected to store a reference to the shared
    :class:`~actx.http.AsyncHTTPClient` and use it for all network I/O.
    """

    def __init__(self, http: "AsyncHTTPClient") -> None:
        self.http = http

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Human-readable identifier (used in logs and source tracking)."""
        ...

    # ------------------------------------------------------------------
    # Person / Actor
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def search_person(self, query: str) -> "PersonResult | None":
        """Search for a person by name and return a partial result."""
        ...

    # ------------------------------------------------------------------
    # Media (Movie / TV)
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def search_media(
        self, query: str, media_type: str = "movie"
    ) -> "MediaResult | None":
        """Search for a movie or TV show and return a partial result."""
        ...

    # ------------------------------------------------------------------
    # Details and External IDs
    # ------------------------------------------------------------------

    async def get_movie_details(
        self, movie_id: int | str
    ) -> dict | None:
        """Get detailed movie metadata by ID."""
        return None

    async def get_person_imdb(
        self, person_id: int | str
    ) -> dict | str | None:
        """Get IMDb identifier or metadata for a person."""
        return None

    async def get_seasons(
        self, series_id: str, season: int = 1
    ) -> dict | None:
        """Get TV series season and episode list."""
        return None

    async def get_tv_series(
        self, query_or_id: str
    ) -> "TVSeries | None":
        """Get full TV series hierarchy and metadata."""
        return None

    async def get_season_details(
        self, series_id: str, season_number: int = 1
    ) -> "Season | None":
        """Get metadata and episodes for a specific season."""
        return None

    async def get_media_stills(
        self, title_id: str
    ) -> dict | None:
        """Get media stills / photo gallery."""
        return None
