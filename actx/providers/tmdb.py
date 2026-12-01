"""
ACTX — TMDB provider (Enhanced Mode).

Uses the TMDB v3 REST API to fetch person and media data.  This provider
is only activated when the user supplies a ``tmdb_api_key`` during
initialization.

Migrated from the legacy ``engine.py`` and ``MZ_SZ.py`` modules with
the following improvements:
- Fully async (aiohttp via :class:`~actx.http.AsyncHTTPClient`)
- Returns unified :class:`PersonResult` / :class:`MediaResult` models
- Cleaner error handling
"""

from __future__ import annotations

import logging
from typing import Any

from actx.http import AsyncHTTPClient
from actx.models.base import DataSource
from actx.models.person import PersonResult, WorkCredit
from actx.models.media import MediaResult, CastMember
from actx.models.episode import EpisodeResult, SeasonResult
from actx.utils import normalize_air_date, clean_overview, parse_runtime_minutes
from actx.providers.base import BaseProvider

logger = logging.getLogger("actx.providers.tmdb")

_BASE = "https://api.themoviedb.org/3"
_IMG = "https://image.tmdb.org/t/p/w500"
_IMG_ORIGINAL = "https://image.tmdb.org/t/p/original"


class TMDbProvider(BaseProvider):
    """
    Enhanced Mode provider: talks to the TMDB v3 API.

    Requires a valid TMDB API key passed at construction time.
    """

    def __init__(self, http: AsyncHTTPClient, api_key: str) -> None:
        super().__init__(http)
        self._key = api_key

    @property
    def name(self) -> str:
        return "tmdb"

    def _params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """Build query params with the API key pre-filled."""
        p: dict[str, Any] = {"api_key": self._key}
        if extra:
            p.update(extra)
        return p

    # ==================================================================
    # Person search
    # ==================================================================

    async def search_person(self, query: str) -> PersonResult | None:
        try:
            # Step 1: Search
            data = await self.http.get_json(
                f"{_BASE}/search/person",
                params=self._params({"query": query, "include_adult": "false"}),
            )
            if not data:
                return None

            results = data.get("results", [])
            if not results:
                return None

            results.sort(key=lambda x: x.get("popularity", 0), reverse=True)
            person_id = results[0]["id"]

            # Step 2: Full details + movie credits + external IDs
            full = await self.http.get_json(
                f"{_BASE}/person/{person_id}",
                params=self._params({"append_to_response": "movie_credits,external_ids"}),
            )
            if not full:
                return None

            # External IDs
            ext = full.get("external_ids", {})
            imdb_id = ext.get("imdb_id")

            # Build works list (cast + crew, de-duplicated)
            works = self._build_works(full.get("movie_credits", {}))

            return PersonResult(
                name=full.get("name"),
                imdb_id=imdb_id,
                tmdb_id=person_id,
                biography=full.get("biography") or None,
                birthday=full.get("birthday"),
                deathday=full.get("deathday"),
                birthplace=full.get("place_of_birth"),
                image_url=f"{_IMG}{full['profile_path']}" if full.get("profile_path") else None,
                imdb_url=f"https://www.imdb.com/name/{imdb_id}/" if imdb_id else None,
                works=works,
                sources=[DataSource.TMDB],
            )

        except Exception as exc:
            logger.error("TMDB person search failed for '%s': %s", query, exc)
            return None

    # ==================================================================
    # Media search
    # ==================================================================

    async def search_media(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        try:
            # Step 1: Search
            data = await self.http.get_json(
                f"{_BASE}/search/{media_type}",
                params=self._params({
                    "query": query,
                    "include_adult": "false",
                    "language": "en-US",
                }),
            )
            if not data:
                return None

            results = data.get("results", [])
            if not results:
                return None

            results.sort(key=lambda x: x.get("popularity", 0), reverse=True)
            entity_id = results[0]["id"]

            # Step 2: Full details
            credits_key = "aggregate_credits" if media_type == "tv" else "credits"
            full = await self.http.get_json(
                f"{_BASE}/{media_type}/{entity_id}",
                params=self._params({"append_to_response": f"{credits_key},external_ids"}),
            )
            if not full:
                return None

            # Credits
            credits_block = full.get(credits_key, {})
            crew = credits_block.get("crew", [])
            cast_raw = credits_block.get("cast", [])

            # External IDs
            ext = full.get("external_ids", {})
            imdb_id = ext.get("imdb_id")

            # Director
            director = next(
                (c["name"] for c in crew if c.get("job") == "Director"), None
            )

            # Writer
            writer = next(
                (c["name"] for c in crew if c.get("job") in ("Writer", "Screenplay", "Author")),
                None,
            )

            # Cast
            cast = [
                CastMember(
                    id=m.get("id"),
                    name=m.get("name"),
                    role=(
                        m.get("character")
                        or next(
                            (r.get("character") for r in m.get("roles", []) if r.get("character")),
                            None,
                        )
                    ),
                    image_url=f"{_IMG}{m['profile_path']}" if m.get("profile_path") else None,
                )
                for m in cast_raw
                if m.get("name")
            ]

            # Runtime
            runtime = full.get("runtime")
            if media_type == "tv":
                ep_rt = full.get("episode_run_time", [])
                runtime = ep_rt[0] if ep_rt else None

            result = MediaResult(
                title=full.get("title") or full.get("name"),
                media_type=media_type,
                imdb_id=imdb_id,
                tmdb_id=entity_id,
                overview=full.get("overview") or None,
                poster_url=f"{_IMG}{full['poster_path']}" if full.get("poster_path") else None,
                release_date=full.get("release_date") or full.get("first_air_date"),
                rating=round(full.get("vote_average", 0), 1),
                genres=[g["name"] for g in full.get("genres", [])],
                runtime=runtime,
                status=full.get("status"),
                director=director,
                writer=writer,
                cast=cast,
                budget=full.get("budget"),
                production_countries=[c["name"] for c in full.get("production_countries", []) if c.get("name")],
                production_companies=[c["name"] for c in full.get("production_companies", []) if c.get("name")],
                imdb_url=f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
                sources=[DataSource.TMDB],
            )

            # TV-specific fields
            if media_type == "tv":
                result.seasons_count = full.get("number_of_seasons")
                result.episodes_count = full.get("number_of_episodes")
                created_by = full.get("created_by", [])
                result.creator = created_by[0].get("name") if created_by else None

            return result

        except Exception as exc:
            logger.error("TMDB media search failed for '%s': %s", query, exc)
            return None

    # ==================================================================
    # Helpers
    # ==================================================================

    def _build_works(self, credits: dict[str, Any]) -> list[WorkCredit]:
        """
        Merge cast and crew credits into a single de-duplicated list,
        sorted by popularity.  Returns the top 50 entries.
        """
        combined: dict[int, WorkCredit] = {}

        for m in credits.get("cast", []):
            m_id = m.get("id")
            if m_id:
                combined[m_id] = WorkCredit(
                    id=m_id,
                    title=m.get("title") or m.get("name"),
                    role=m.get("character", "Actor"),
                    year=(m.get("release_date") or "")[:4] or None,
                    poster_url=f"{_IMG}{m['poster_path']}" if m.get("poster_path") else None,
                    media_type="movie",
                    popularity=m.get("popularity", 0),
                )

        target_jobs = {"Director", "Writer", "Screenplay", "Story", "Author"}
        for m in credits.get("crew", []):
            if m.get("job") in target_jobs:
                m_id = m.get("id")
                if m_id:
                    if m_id in combined:
                        combined[m_id].role = f"{combined[m_id].role} / {m.get('job')}"
                    else:
                        combined[m_id] = WorkCredit(
                            id=m_id,
                            title=m.get("title") or m.get("name"),
                            role=m.get("job"),
                            year=(m.get("release_date") or "")[:4] or None,
                            poster_url=f"{_IMG}{m['poster_path']}" if m.get("poster_path") else None,
                            media_type="movie",
                            popularity=m.get("popularity", 0),
                        )

        works = list(combined.values())
        works.sort(key=lambda w: w.popularity or 0, reverse=True)
        return works[:50]

    # ==================================================================
    # Movie Details
    # ==================================================================

    async def get_movie_details(self, movie_id: int | str) -> dict | None:
        try:
            res = await self.http.get_json(
                f"{_BASE}/movie/{movie_id}",
                params=self._params({"append_to_response": "credits"}),
            )
            if not res or not isinstance(res, dict):
                return None

            crew = res.get("credits", {}).get("crew", [])
            director = next((m["name"] for m in crew if m.get("job") == "Director"), "N/A")
            writer = next(
                (m["name"] for m in crew if m.get("job") in ["Writer", "Screenplay", "Story"]),
                "N/A",
            )

            details = {
                "runtime": res.get("runtime", 0),
                "director": director,
                "writer": writer,
                "rating": round(res.get("vote_average", 0), 1),
                "production_countries": [
                    country.get("name")
                    for country in res.get("production_countries", [])
                    if country.get("name")
                ],
                "production_companies": [
                    company.get("name")
                    for company in res.get("production_companies", [])
                    if company.get("name")
                ],
                "cast": [
                    {
                        "id": member.get("id"),
                        "name": member.get("name"),
                        "image": f"{_IMG}{member.get('profile_path')}" if member.get("profile_path") else None,
                        "role": member.get("character", "N/A"),
                    }
                    for member in res.get("credits", {}).get("cast", [])
                    if member.get("name")
                ],
            }
            return details
        except Exception as exc:
            logger.error("TMDB get_movie_details failed for '%s': %s", movie_id, exc)
            return None

    # ==================================================================
    # Person IMDb ID resolution
    # ==================================================================

    async def get_person_imdb(self, person_id: int | str) -> dict | None:
        try:
            res = await self.http.get_json(
                f"{_BASE}/person/{person_id}/external_ids",
                params=self._params(),
            )
            if not res or not isinstance(res, dict):
                return None

            imdb_id = res.get("imdb_id")
            if imdb_id:
                return {
                    "person_id": person_id,
                    "imdb_id": imdb_id,
                    "imdb_url": f"https://www.imdb.com/name/{imdb_id}/",
                    "url": f"https://www.imdb.com/name/{imdb_id}/",
                }
            return None
        except Exception as exc:
            logger.error("TMDB get_person_imdb failed for '%s': %s", person_id, exc)
            return None

    # ==================================================================
    # Seasons & Episodes
    # ==================================================================

    async def get_seasons(self, series_id: str, season: int = 1) -> SeasonResult | None:
        """Fetch TV series season and episode list via TMDB API."""
        try:
            sid_str = str(series_id).strip()
            tv_id = None

            if sid_str.startswith("tt"):
                # Find TMDB ID from IMDb ID
                find_res = await self.http.get_json(
                    f"{_BASE}/find/{sid_str}",
                    params=self._params({"external_source": "imdb_id"}),
                )
                if find_res and isinstance(find_res, dict):
                    tv_results = find_res.get("tv_results", [])
                    if tv_results:
                        tv_id = tv_results[0].get("id")
            elif sid_str.isdigit():
                tv_id = int(sid_str)

            if not tv_id:
                # Search TV show by query/name
                search_res = await self.http.get_json(
                    f"{_BASE}/search/tv",
                    params=self._params({"query": sid_str}),
                )
                if search_res and isinstance(search_res, dict):
                    results = search_res.get("results", [])
                    if results:
                        tv_id = results[0].get("id")

            if not tv_id:
                return None

            # Fetch season data and series info concurrently
            season_task = self.http.get_json(
                f"{_BASE}/tv/{tv_id}/season/{season}",
                params=self._params(),
            )
            series_task = self.http.get_json(
                f"{_BASE}/tv/{tv_id}",
                params=self._params(),
            )

            season_data, series_data = await asyncio.gather(season_task, series_task)

            if not season_data or not isinstance(season_data, dict):
                return None

            total_seasons = None
            if series_data and isinstance(series_data, dict):
                total_seasons = series_data.get("number_of_seasons")

            episodes_raw = season_data.get("episodes", [])
            episodes: list[EpisodeResult] = []

            for ep in episodes_raw:
                if not isinstance(ep, dict):
                    continue

                ep_num = ep.get("episode_number") or len(episodes) + 1
                still_path = ep.get("still_path")
                thumbnail = f"{_IMG_ORIGINAL}{still_path}" if still_path else None

                crew = ep.get("crew", []) or []
                director = next(
                    (c.get("name") for c in crew if isinstance(c, dict) and c.get("job") == "Director"),
                    None,
                )
                writer = next(
                    (
                        c.get("name")
                        for c in crew
                        if isinstance(c, dict) and c.get("job") in ("Writer", "Screenplay", "Author", "Story")
                    ),
                    None,
                )

                guest_stars: list[CastMember] = []
                for g in ep.get("guest_stars", []) or []:
                    if isinstance(g, dict) and g.get("name"):
                        g_img = f"{_IMG}{g.get('profile_path')}" if g.get("profile_path") else None
                        guest_stars.append(
                            CastMember(
                                id=g.get("id"),
                                name=g.get("name"),
                                role=g.get("character") or "Guest Star",
                                image_url=g_img,
                            )
                        )

                ep_rating = ep.get("vote_average")
                ep_votes = ep.get("vote_count")

                episodes.append(
                    EpisodeResult(
                        episode_number=int(ep_num),
                        season_number=season,
                        overall_index=None,
                        title=ep.get("name") or f"Episode {ep_num}",
                        overview=clean_overview(ep.get("overview")),
                        thumbnail_url=thumbnail,
                        air_date=normalize_air_date(ep.get("air_date")),
                        runtime=parse_runtime_minutes(ep.get("runtime")),
                        rating=round(float(ep_rating), 1) if ep_rating is not None else None,
                        vote_count=int(ep_votes) if ep_votes is not None else None,
                        director=director,
                        writer=writer,
                        guest_stars=guest_stars,
                        sources=[DataSource.TMDB],
                    )
                )

            return SeasonResult(
                series_id=str(sid_str),
                season_number=season,
                total_seasons=total_seasons,
                title=season_data.get("name") or f"Season {season}",
                overview=clean_overview(season_data.get("overview")),
                air_date=normalize_air_date(season_data.get("air_date")),
                episodes=episodes,
                sources=[DataSource.TMDB],
            )
        except Exception as exc:
            logger.error("TMDB get_seasons failed for %s S%s: %s", series_id, season, exc)
            return None
