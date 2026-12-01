"""
ACTX — TVMaze provider (Zero-Key TV & Episode Scraping).

Fetches deep TV show metadata, chronological seasons, episode thumbnails,
runtimes, ratings, synopses, and guest stars using the free, open TVMaze REST API.
Zero mandatory API keys required. Compatible with Python 3.14.
"""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
from typing import Any
from urllib.parse import quote

from actx.http import AsyncHTTPClient
from actx.models.base import DataSource
from actx.models.episode import EpisodeResult, SeasonResult
from actx.models.media import CastMember, MediaResult
from actx.models.person import PersonResult
from actx.providers.base import BaseProvider
from actx.utils import clean_overview, normalize_air_date, parse_runtime_minutes

logger = logging.getLogger("actx.providers.tvmaze")

_TVMAZE_BASE = "https://api.tvmaze.com"


class TVMazeProvider(BaseProvider):
    """
    Zero-Key TV and Episode data provider powered by TVMaze.
    """

    def __init__(self, http: AsyncHTTPClient) -> None:
        super().__init__(http)

    @property
    def name(self) -> str:
        return "tvmaze"

    # ==================================================================
    # Person Search
    # ==================================================================

    @staticmethod
    def _normalize_name(text: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", text.lower())).strip()

    async def search_person(self, query: str) -> PersonResult | None:
        """Person search via TVMaze people API with name-similarity filtering."""
        try:
            url = f"{_TVMAZE_BASE}/search/people"
            data = await self.http.get_json(url, params={"q": query.strip()})
            if not data or not isinstance(data, list) or len(data) == 0:
                return None

            norm_q = self._normalize_name(query)
            if not norm_q:
                return None

            best_person = None
            best_score = 0.0
            for entry in data[:5]:
                cand = (entry or {}).get("person") or {}
                cname = cand.get("name")
                if not cname:
                    continue
                norm_c = self._normalize_name(cname)
                if norm_c == norm_q:
                    best_person = cand
                    best_score = 1.0
                    break
                # Very short single-token queries (e.g. "It") require exact match
                if len(norm_q) <= 3 and " " not in norm_q:
                    continue
                ratio = difflib.SequenceMatcher(None, norm_q, norm_c).ratio()
                if ratio >= 0.86 and ratio > best_score:
                    best_person = cand
                    best_score = ratio

            if not best_person:
                return None

            person = best_person
            name = person.get("name")

            img = person.get("image") or {}
            image_url = img.get("original") or img.get("medium")

            return PersonResult(
                name=name,
                birthday=normalize_air_date(person.get("birthday")),
                deathday=normalize_air_date(person.get("deathday")),
                birthplace=person.get("country", {}).get("name") if person.get("country") else None,
                image_url=image_url,
                sources=[DataSource.TVMAZE],
            )
        except Exception as exc:
            logger.warning("TVMaze person search failed for '%s': %s", query, exc)
            return None

    # ==================================================================
    # Media Search
    # ==================================================================

    async def search_media(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        """Search TV series metadata via TVMaze singlesearch."""
        if media_type != "tv":
            return None

        try:
            url = f"{_TVMAZE_BASE}/singlesearch/shows"
            show = await self.http.get_json(url, params={"q": query.strip(), "embed": "cast"})
            if not show or not isinstance(show, dict) or not show.get("name"):
                return None

            return self._build_media_result(show)
        except Exception as exc:
            logger.warning("TVMaze media search failed for '%s': %s", query, exc)
            return None

    def _build_media_result(self, show: dict[str, Any]) -> MediaResult:
        """Transform TVMaze show payload to MediaResult."""
        externals = show.get("externals", {}) or {}
        imdb_id = externals.get("imdb")
        thetvdb_id = externals.get("thetvdb")
        tvrage_id = externals.get("tvrage")

        img = show.get("image") or {}
        poster = img.get("original") or img.get("medium")

        rating_dict = show.get("rating") or {}
        rating = rating_dict.get("average")

        cast_members = []
        embedded = show.get("_embedded", {}) or {}
        for c in embedded.get("cast", []):
            p = c.get("person", {}) or {}
            ch = c.get("character", {}) or {}
            p_img = p.get("image") or {}
            c_name = p.get("name")
            if c_name:
                cast_members.append(
                    CastMember(
                        id=p.get("id"),
                        name=c_name,
                        role=ch.get("name", "Actor"),
                        image_url=p_img.get("original") or p_img.get("medium"),
                    )
                )

        schedule = show.get("schedule", {}) or {}
        network = show.get("network", {}) or show.get("webChannel", {}) or {}

        return MediaResult(
            title=show.get("name"),
            media_type="tv",
            imdb_id=imdb_id,
            overview=clean_overview(show.get("summary")),
            poster_url=poster,
            release_date=normalize_air_date(show.get("premiered")),
            rating=float(rating) if rating is not None else None,
            genres=show.get("genres", []) or [],
            runtime=parse_runtime_minutes(show.get("averageRuntime") or show.get("runtime")),
            status=show.get("status", "Ended"),
            cast=cast_members,
            imdb_url=f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
            sources=[DataSource.TVMAZE],
        )

    # ==================================================================
    # Seasons & Episodes
    # ==================================================================

    async def _resolve_show(self, series_id: str) -> dict[str, Any] | None:
        """Resolve series ID to TVMaze show payload."""
        sid_str = str(series_id).strip()

        # 1. Lookup by IMDb ID if tt prefix or 7-8 digit IMDb id
        if sid_str.startswith("tt"):
            data = await self.http.get_json(
                f"{_TVMAZE_BASE}/lookup/shows",
                params={"imdb": sid_str},
            )
            if data and isinstance(data, dict) and data.get("id"):
                return data

        # 2. Check if direct TVMaze show ID (numeric, < 1000000)
        if sid_str.isdigit() and len(sid_str) < 7:
            data = await self.http.get_json(f"{_TVMAZE_BASE}/shows/{sid_str}")
            if data and isinstance(data, dict) and data.get("id"):
                return data

        # 3. Fallback to singlesearch by title
        clean_title = sid_str.replace("-", " ").replace("_", " ")
        data = await self.http.get_json(
            f"{_TVMAZE_BASE}/singlesearch/shows",
            params={"q": clean_title},
        )
        if data and isinstance(data, dict) and data.get("id"):
            return data

        return None

    async def get_seasons(
        self, series_id: str, season: int = 1
    ) -> SeasonResult | None:
        """
        Fetch season episodes with high-res thumbnails, chronological ordering,
        ratings, runtimes, and guest stars.
        """
        try:
            show = await self._resolve_show(series_id)
            if not show or not show.get("id"):
                return None

            show_id = show["id"]
            externals = show.get("externals", {}) or {}
            imdb_id = externals.get("imdb") or (series_id if series_id.startswith("tt") else None)

            # Concurrent retrieval of show seasons and all episodes
            seasons_task = self.http.get_json(f"{_TVMAZE_BASE}/shows/{show_id}/seasons")
            episodes_task = self.http.get_json(f"{_TVMAZE_BASE}/shows/{show_id}/episodes", params={"specials": 1})

            seasons_raw, episodes_raw = await asyncio.gather(seasons_task, episodes_task)

            # Defensive parsing of seasons metadata
            total_seasons = None
            season_title = None
            season_overview = None
            season_air_date = None

            if isinstance(seasons_raw, list):
                regular_seasons = [s for s in seasons_raw if isinstance(s, dict) and s.get("number") is not None]
                total_seasons = len(regular_seasons) if regular_seasons else len(seasons_raw)

                for s_entry in seasons_raw:
                    if isinstance(s_entry, dict) and s_entry.get("number") == season:
                        season_title = s_entry.get("name")
                        season_overview = clean_overview(s_entry.get("summary"))
                        season_air_date = normalize_air_date(s_entry.get("premiereDate"))
                        break

            if not isinstance(episodes_raw, list):
                return None

            # Calculate absolute / overall index across all episodes in order
            target_episodes_data: list[tuple[int, dict[str, Any]]] = []
            overall_counter = 0

            for ep in episodes_raw:
                if not isinstance(ep, dict):
                    continue
                # Increment overall counter for regular episodes
                if ep.get("number") is not None:
                    overall_counter += 1
                    ep_overall = overall_counter
                else:
                    ep_overall = None

                if ep.get("season") == season:
                    target_episodes_data.append((ep_overall, ep))

            if not target_episodes_data:
                return None

            # Batch fetch guest stars for target episodes in parallel
            guest_tasks = [
                self._safe_fetch_guestcast(ep_dict.get("id"))
                for _, ep_dict in target_episodes_data
            ]
            guest_results = await asyncio.gather(*guest_tasks)

            # Build EpisodeResult objects
            parsed_episodes: list[EpisodeResult] = []
            for (ep_overall, ep_dict), guest_stars in zip(target_episodes_data, guest_results):
                ep_num = ep_dict.get("number")
                if ep_num is None:
                    # Specials or unnumbered episodes
                    ep_num = len(parsed_episodes) + 1

                img_block = ep_dict.get("image") or {}
                # Prioritize original uncompressed resolution over medium
                thumb = img_block.get("original") or img_block.get("medium")

                rating_block = ep_dict.get("rating") or {}
                ep_rating = rating_block.get("average")

                ep_result = EpisodeResult(
                    episode_number=int(ep_num),
                    season_number=season,
                    overall_index=ep_overall,
                    title=ep_dict.get("name") or f"Episode {ep_num}",
                    overview=clean_overview(ep_dict.get("summary")),
                    thumbnail_url=thumb,
                    air_date=normalize_air_date(ep_dict.get("airdate")),
                    runtime=parse_runtime_minutes(ep_dict.get("runtime")),
                    rating=float(ep_rating) if ep_rating is not None else None,
                    vote_count=None,
                    director=None,
                    writer=None,
                    guest_stars=guest_stars,
                    sources=[DataSource.TVMAZE],
                )
                parsed_episodes.append(ep_result)

            season_res = SeasonResult(
                series_id=imdb_id or str(show_id),
                season_number=season,
                total_seasons=total_seasons,
                title=season_title,
                overview=season_overview,
                air_date=season_air_date,
                episodes=parsed_episodes,
                sources=[DataSource.TVMAZE],
            )
            return season_res

        except Exception as exc:
            logger.error("TVMaze get_seasons failed for %s S%s: %s", series_id, season, exc)
            return None

    async def _safe_fetch_guestcast(self, episode_id: int | str | None) -> list[CastMember]:
        """Fetch guest stars for a single episode without throwing exceptions."""
        if not episode_id:
            return []

        try:
            url = f"{_TVMAZE_BASE}/episodes/{episode_id}"
            data = await self.http.get_json(url, params={"embed": "guestcast"})
            if not data or not isinstance(data, dict):
                return []

            embedded = data.get("_embedded", {}) or {}
            raw_guests = embedded.get("guestcast", []) or []
            guest_members: list[CastMember] = []

            for item in raw_guests:
                if not isinstance(item, dict):
                    continue
                p = item.get("person", {}) or {}
                ch = item.get("character", {}) or {}
                p_name = p.get("name")
                if not p_name:
                    continue

                p_img = p.get("image") or {}
                img_url = p_img.get("original") or p_img.get("medium")

                guest_members.append(
                    CastMember(
                        id=p.get("id"),
                        name=p_name,
                        role=ch.get("name", "Guest Star"),
                        image_url=img_url,
                    )
                )

            return guest_members
        except Exception as exc:
            logger.debug("Guestcast fetch failed for episode %s: %s", episode_id, exc)
            return []
