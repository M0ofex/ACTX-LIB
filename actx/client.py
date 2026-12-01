"""
ACTX — Main client (public API).

This is the primary entry-point for developers using ACTX.  It wires
together configuration, caching, providers, and the data resolver into
a single, easy-to-use interface.

Usage
-----
**Zero-Key Mode** (default — no API key required)::

    from actx import ACTX

    engine = ACTX()
    actor = engine.search_person_sync("Tom Hanks")
    print(actor.name, actor.biography)

**Enhanced Mode** (with TMDB key for faster, richer data)::

    engine = ACTX(tmdb_api_key="your_key_here")
    movie = engine.search_media_sync("Inception", media_type="movie")
    print(movie.title, movie.rating)
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from actx.config import ACTXConfig, OperationMode
from actx.cache import CacheManager
from actx.http import AsyncHTTPClient
from actx.providers.imdb import IMDbProvider
from actx.providers.wikipedia import WikipediaProvider
from actx.providers.tmdb import TMDbProvider
from actx.providers.tvmaze import TVMazeProvider
from actx.resolver import DataResolver
from actx.models.person import PersonResult
from actx.models.media import MediaResult
from actx.models.tv import TVSeries, Season, Episode
from actx.models.episode import SeasonResult, EpisodeResult

logger = logging.getLogger("actx")


class ACTX:
    """
    ACTX — Movie & Actor Intelligence Engine.

    Parameters
    ----------
    tmdb_api_key : str or None
        Pass a TMDB API key to enable Enhanced Mode.
        Omit (or ``None``) for Zero-Key Mode (scraping only).
    cache_strategy : str
        ``"memory"`` | ``"file"`` | ``"both"`` | ``"none"``
    cache_ttl : int
        Cache time-to-live in seconds (default 3600).
    cache_dir : str or None
        Directory for the file cache layer.
    """

    def __init__(
        self,
        tmdb_api_key: str | None = None,
        cf_worker_url: str | None = None,
        cache_strategy: str = "both",
        cache_ttl: int = 3600,
        cache_dir: str | None = None,
        **kwargs: Any,
    ) -> None:
        key = tmdb_api_key or kwargs.get("api_key")
        self._config = ACTXConfig(
            tmdb_api_key=key,
            cf_worker_url=cf_worker_url,
            cache_strategy=cache_strategy,
            cache_ttl=cache_ttl,
            cache_dir=cache_dir,
        )
        self._cache = CacheManager(
            strategy=cache_strategy,
            ttl=cache_ttl,
            cache_dir=cache_dir,
        )
        self._http = AsyncHTTPClient(
            max_concurrent=self._config.http_max_concurrent,
            timeout=self._config.http_timeout,
            max_retries=self._config.http_max_retries,
            cf_worker_url=self._config.cf_worker_url,
        )

        # Build provider list based on mode
        providers = [
            IMDbProvider(self._http),
            TVMazeProvider(self._http),
            WikipediaProvider(self._http),
        ]
        if self._config.mode == OperationMode.ENHANCED:
            providers.insert(0, TMDbProvider(self._http, self._config.tmdb_api_key))

        self._resolver = DataResolver(providers)

        mode_label = self._config.mode.value.replace("_", "-").title()
        worker_info = f" (Edge Worker: {self._config.cf_worker_url})" if self._config.cf_worker_url else ""
        logger.info("ACTX initialized in %s Mode%s", mode_label, worker_info)

    # ==================================================================
    # Properties
    # ==================================================================

    @property
    def mode(self) -> str:
        """Current operating mode: ``'zero_key'`` or ``'enhanced'``."""
        return self._config.mode.value

    @property
    def cf_worker_url(self) -> str | None:
        """Configured Cloudflare Worker edge URL, if any."""
        return self._config.cf_worker_url

    @property
    def worker_enabled(self) -> bool:
        """Whether edge scraping via Cloudflare Worker is active."""
        return self._http.has_worker

    @property
    def cache_stats(self) -> dict[str, Any]:
        """Return cache hit/miss statistics."""
        return self._cache.stats()

    # ==================================================================
    # Async API
    # ==================================================================

    _NEGATIVE_CACHE_TTL = 300

    async def search_person(self, name: str) -> PersonResult | None:
        """Search for an actor / person by name (async)."""
        cache_key = f"person:{name.lower().strip()}"
        cached = self._cache.get(cache_key)
        if cached:
            if isinstance(cached, dict) and cached.get("_negative"):
                return None
            return self._dict_to_person(cached)

        result, is_authoritative = await self._resolver._resolve_person_checked(name)
        if result:
            if not result._is_degraded:
                self._cache.set(cache_key, result.to_dict())
        elif is_authoritative:
            self._cache.set(cache_key, {"_negative": True}, ttl=min(self._NEGATIVE_CACHE_TTL, self._config.cache_ttl))
        return result

    async def search_media(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        """Search for a movie or TV show (async)."""
        cache_key = f"media:{media_type}:{query.lower().strip()}"
        cached = self._cache.get(cache_key)
        if cached:
            if isinstance(cached, dict) and cached.get("_negative"):
                return None
            return self._dict_to_media(cached)

        result, is_authoritative = await self._resolver._resolve_media_checked(query, media_type)
        if result:
            if not result._is_degraded:
                self._cache.set(cache_key, result.to_dict())
        elif is_authoritative:
            self._cache.set(cache_key, {"_negative": True}, ttl=min(self._NEGATIVE_CACHE_TTL, self._config.cache_ttl))
        return result

    async def search_all(self, query: str) -> dict:
        """Universal search: person + movie + TV in one call (async)."""
        return await self._resolver.resolve_all(query)

    async def search_actor(self, name: str) -> dict | None:
        """Search for an actor by name and return a serialized dictionary."""
        res = await self.search_person(name)
        return res.to_dict() if res else None

    async def get_movie_details(self, movie_id: int | str) -> dict:
        """Get movie metadata by ID (async)."""
        cache_key = f"movie_details:{movie_id}"
        cached = self._cache.get(cache_key)
        if cached:
            return cached

        details = await self._resolver.resolve_movie_details(movie_id)
        if details:
            self._cache.set(cache_key, details)
        return details

    async def get_person_imdb(self, person_id: int | str) -> dict | None:
        """Resolve IMDb profile identifier for a person (async)."""
        cache_key = f"person_imdb:{person_id}"
        cached = self._cache.get(cache_key)
        if cached:
            return cached

        res = await self._resolver.resolve_person_imdb(person_id)
        if res:
            self._cache.set(cache_key, res)
        return res

    async def get_seasons(self, series_id: str, season: int = 1) -> dict | None:
        """Get TV series season and episode metadata (async)."""
        cache_key = f"seasons:{series_id}:{season}"
        cached = self._cache.get(cache_key)
        if cached:
            return cached

        res = await self._resolver.resolve_seasons(series_id, season=season)
        if res:
            res_dict = res.to_dict() if hasattr(res, "to_dict") else res
            self._cache.set(cache_key, res_dict)
            return res_dict
        return None

    async def get_season_result(self, series_id: str, season: int = 1) -> SeasonResult | None:
        """Get TV series season object containing typed EpisodeResult array (async)."""
        return await self._resolver.resolve_seasons(series_id, season=season)

    async def get_seasons_batch(
        self, series_id: str, seasons: list[int] | range
    ) -> list[dict]:
        """
        Asynchronously batch fetch episode details across seasons without
        blocking the main event loop.
        """
        s_list = list(seasons)
        season_objs = await self._resolver.resolve_seasons_batch(series_id, s_list)
        return [s.to_dict() for s in season_objs]

    async def get_tv_series(self, query_or_id: str) -> TVSeries | None:
        """Get deep TV series hierarchy and metadata (async)."""
        cache_key = f"tv_series:{query_or_id.lower().strip()}"
        cached = self._cache.get(cache_key)
        if cached:
            return self._dict_to_tv_series(cached)

        res = await self._resolver.resolve_tv_series(query_or_id)
        if res:
            self._cache.set(cache_key, res.to_dict())
        return res

    async def get_season(self, series_id: str, season: int = 1) -> Season | None:
        """Get TV series season and episode metadata (async)."""
        cache_key = f"season_obj:{series_id.lower().strip()}:{season}"
        cached = self._cache.get(cache_key)
        if cached:
            return self._dict_to_season(cached)

        res = await self._resolver.resolve_season(series_id, season_number=season)
        if res:
            self._cache.set(cache_key, res.to_dict())
        return res

    async def get_tv_season(self, series_id: str, season_number: int = 1) -> dict | None:
        """Get TV series season metadata and complete episode list (async)."""
        return await self.get_seasons(series_id, season=season_number)

    async def get_tv_episode(
        self, series_id: str, season_number: int = 1, episode_number: int = 1
    ) -> dict | None:
        """Get single episode details (async)."""
        cache_key = f"episode:{series_id}:{season_number}:{episode_number}"
        cached = self._cache.get(cache_key)
        if cached:
            return cached

        season_data = await self.get_seasons(series_id, season=season_number)
        if season_data and isinstance(season_data, dict):
            episodes = season_data.get("episodes", [])
            for ep in episodes:
                if ep.get("episode_number") == episode_number:
                    ep_dict = dict(ep)
                    ep_dict.setdefault("series_id", series_id)
                    ep_dict.setdefault("season_number", season_number)
                    self._cache.set(cache_key, ep_dict)
                    return ep_dict
        return None

    async def get_media_stills(self, title_id: str) -> dict | None:
        """Get media stills and photo gallery (async)."""
        cache_key = f"media_stills:{title_id}"
        cached = self._cache.get(cache_key)
        if cached:
            return cached

        res = await self._resolver.resolve_media_stills(title_id)
        if res:
            self._cache.set(cache_key, res)
        return res

    async def close(self) -> None:
        """Release the underlying HTTP session."""
        await self._http.close()

    # ==================================================================
    # Sync wrappers (for non-async callers)
    # ==================================================================

    def search_person_sync(self, name: str) -> PersonResult | None:
        """Synchronous wrapper around :meth:`search_person`."""
        return self._run(self.search_person(name))

    def search_actor_sync(self, name: str) -> dict | None:
        """Synchronous wrapper around :meth:`search_actor`."""
        return self._run(self.search_actor(name))

    def search_media_sync(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        """Synchronous wrapper around :meth:`search_media`."""
        return self._run(self.search_media(query, media_type))

    def search_all_sync(self, query: str) -> dict:
        """Synchronous wrapper around :meth:`search_all`."""
        return self._run(self.search_all(query))

    def get_movie_details_sync(self, movie_id: int | str) -> dict:
        """Synchronous wrapper around :meth:`get_movie_details`."""
        return self._run(self.get_movie_details(movie_id))

    def get_person_imdb_sync(self, person_id: int | str) -> dict | None:
        """Synchronous wrapper around :meth:`get_person_imdb`."""
        return self._run(self.get_person_imdb(person_id))

    def get_seasons_sync(self, series_id: str, season: int = 1) -> dict | None:
        """Synchronous wrapper around :meth:`get_seasons`."""
        return self._run(self.get_seasons(series_id, season))

    def get_season_result_sync(self, series_id: str, season: int = 1) -> SeasonResult | None:
        """Synchronous wrapper around :meth:`get_season_result`."""
        return self._run(self.get_season_result(series_id, season))

    def get_seasons_batch_sync(
        self, series_id: str, seasons: list[int] | range
    ) -> list[dict]:
        """Synchronous wrapper around :meth:`get_seasons_batch`."""
        return self._run(self.get_seasons_batch(series_id, seasons))

    def get_tv_series_sync(self, query_or_id: str) -> TVSeries | None:
        """Synchronous wrapper around :meth:`get_tv_series`."""
        return self._run(self.get_tv_series(query_or_id))

    def get_tv_season_sync(self, series_id: str, season_number: int = 1) -> dict | None:
        """Synchronous wrapper around :meth:`get_tv_season`."""
        return self._run(self.get_tv_season(series_id, season_number))

    def get_tv_episode_sync(
        self, series_id: str, season_number: int = 1, episode_number: int = 1
    ) -> dict | None:
        """Synchronous wrapper around :meth:`get_tv_episode`."""
        return self._run(self.get_tv_episode(series_id, season_number, episode_number))

    def get_season_sync(self, series_id: str, season: int = 1) -> Season | None:
        """Synchronous wrapper around :meth:`get_season`."""
        return self._run(self.get_season(series_id, season))

    def get_media_stills_sync(self, title_id: str) -> dict | None:
        """Synchronous wrapper around :meth:`get_media_stills`."""
        return self._run(self.get_media_stills(title_id))


    # ==================================================================
    # Cache control
    # ==================================================================

    def clear_cache(self) -> None:
        """Flush all cached data."""
        self._cache.clear()

    # ==================================================================
    # Internals
    # ==================================================================

    @staticmethod
    def _run(coro):
        """Run an async coroutine from sync context."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            # We're inside an existing event loop (e.g. Jupyter)
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, coro).result()
        else:
            return asyncio.run(coro)

    @staticmethod
    def _dict_to_person(d_raw: dict) -> PersonResult:
        """Reconstruct a PersonResult from a cached dict."""
        from actx.models.person import WorkCredit
        from actx.models.base import DataSource

        d = dict(d_raw)
        works_raw = d.pop("works", [])
        sources_raw = d.pop("sources", [])

        works = []
        for w in works_raw:
            w_dict = {
                "id": w.get("id"),
                "title": w.get("title"),
                "role": w.get("role") or w.get("character"),
                "year": w.get("year") or w.get("release"),
                "poster_url": w.get("poster_url") or w.get("poster"),
                "media_type": w.get("media_type"),
                "rating": w.get("rating"),
                "popularity": w.get("popularity"),
            }
            works.append(WorkCredit(**w_dict))

        sources = []
        for s in sources_raw:
            try:
                sources.append(DataSource(s))
            except Exception:
                pass

        person_fields = {
            "name": d.get("name"),
            "imdb_id": d.get("imdb_id"),
            "tmdb_id": d.get("tmdb_id"),
            "biography": d.get("biography"),
            "birthday": d.get("birthday"),
            "deathday": d.get("deathday"),
            "birthplace": d.get("birthplace") or (d.get("place") if d.get("place") != "N/A" else None),
            "image_url": d.get("image_url") or d.get("image"),
            "imdb_url": d.get("imdb_url"),
        }
        return PersonResult(**person_fields, works=works, sources=sources)

    @staticmethod
    def _dict_to_media(d_raw: dict) -> MediaResult:
        """Reconstruct a MediaResult from a cached dict."""
        from actx.models.media import CastMember
        from actx.models.base import DataSource

        d = dict(d_raw)
        cast_raw = d.pop("cast", [])
        sources_raw = d.pop("sources", [])

        cast = []
        for c in cast_raw:
            c_dict = {
                "id": c.get("id"),
                "name": c.get("name"),
                "role": c.get("role") or c.get("character"),
                "image_url": c.get("image_url") or c.get("image"),
            }
            cast.append(CastMember(**c_dict))

        sources = []
        for s in sources_raw:
            try:
                sources.append(DataSource(s))
            except Exception:
                pass

        media_fields = {
            "title": d.get("title"),
            "media_type": d.get("media_type") or d.get("type"),
            "imdb_id": d.get("imdb_id"),
            "tmdb_id": d.get("tmdb_id") or (d.get("id") if isinstance(d.get("id"), int) else None),
            "overview": d.get("overview"),
            "poster_url": d.get("poster_url") or d.get("poster"),
            "release_date": d.get("release_date"),
            "rating": d.get("rating"),
            "genres": d.get("genres", []),
            "runtime": d.get("runtime"),
            "status": d.get("status"),
            "director": d.get("director"),
            "writer": d.get("writer"),
            "budget": d.get("budget"),
            "production_countries": d.get("production_countries", []),
            "production_companies": d.get("production_companies", []),
            "seasons_count": d.get("seasons_count"),
            "episodes_count": d.get("episodes_count"),
            "creator": d.get("creator"),
            "imdb_url": d.get("imdb_url"),
        }
        return MediaResult(**media_fields, cast=cast, sources=sources)

    @staticmethod
    def _dict_to_season(s_raw: dict) -> Season:
        """Reconstruct a Season instance from a cached dict."""
        from actx.models.tv import Season, Episode
        eps_raw = s_raw.get("episodes", [])
        episodes = [
            Episode(
                episode_number=ep.get("episode_number"),
                title=ep.get("title"),
                air_date=ep.get("air_date"),
                overview=ep.get("overview"),
                rating=ep.get("rating"),
                image_url=ep.get("image_url") or ep.get("image"),
                imdb_id=ep.get("imdb_id"),
            )
            for ep in eps_raw
        ]
        return Season(
            season_number=s_raw.get("season_number", 1),
            title=s_raw.get("title"),
            air_date=s_raw.get("air_date"),
            overview=s_raw.get("overview"),
            poster_url=s_raw.get("poster_url") or s_raw.get("poster"),
            episode_count=s_raw.get("episode_count", len(episodes)),
            is_special=s_raw.get("is_special", False),
            episodes=episodes,
        )

    @staticmethod
    def _dict_to_tv_series(d_raw: dict) -> TVSeries:
        """Reconstruct a TVSeries from a cached dict."""
        from actx.models.tv import TVSeries
        from actx.models.media import CastMember
        from actx.models.base import DataSource

        d = dict(d_raw)
        seasons_raw = d.pop("seasons", [])
        cast_raw = d.pop("cast", [])
        sources_raw = d.pop("sources", [])

        seasons = [ACTX._dict_to_season(s) for s in seasons_raw]
        cast = [
            CastMember(
                id=c.get("id"),
                name=c.get("name"),
                role=c.get("role") or c.get("character"),
                image_url=c.get("image_url") or c.get("image"),
            )
            for c in cast_raw
        ]
        sources = []
        for s in sources_raw:
            try:
                sources.append(DataSource(s))
            except Exception:
                pass

        return TVSeries(
            title=d.get("title"),
            imdb_id=d.get("imdb_id"),
            tmdb_id=d.get("tmdb_id") or (d.get("id") if isinstance(d.get("id"), int) else None),
            total_seasons=d.get("total_seasons", 0),
            total_episodes=d.get("total_episodes", 0),
            status=d.get("status"),
            genres=d.get("genres", []),
            network=d.get("network"),
            overview=d.get("overview"),
            poster_url=d.get("poster_url") or d.get("poster"),
            rating=d.get("rating"),
            release_date=d.get("release_date"),
            creator=d.get("creator"),
            cast=cast,
            seasons=seasons,
            imdb_url=d.get("imdb_url"),
            sources=sources,
        )
