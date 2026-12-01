"""
ACTX — Data Resolver.

Orchestrates multiple providers in parallel, collects their partial
results, and merges them into a single unified output.

Merge priority (highest → lowest):
    TMDB → IMDb → Wikipedia

If a provider fails (timeout, 403, exception), it is silently skipped
and the remaining providers fill in the gaps.
"""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
from typing import TYPE_CHECKING

from actx.models.person import PersonResult
from actx.models.media import MediaResult
from actx.models.tv import TVSeries, Season
from actx.models.episode import SeasonResult, EpisodeResult

if TYPE_CHECKING:
    from actx.providers.base import BaseProvider

logger = logging.getLogger("actx.resolver")

# Priority order: higher-priority providers overwrite lower ones.
# TMDB > TVMaze > IMDb > Wikipedia
_SOURCE_PRIORITY = {"tmdb": 0, "tvmaze": 1, "imdb": 2, "wikipedia": 3}


class DataResolver:
    """
    Runs all registered providers concurrently and merges results.

    Parameters
    ----------
    providers : list[BaseProvider]
        The active provider instances (order doesn't matter — results
        are sorted by the ``_SOURCE_PRIORITY`` table before merging).
    """

    def __init__(self, providers: list["BaseProvider"]) -> None:
        self.providers = providers

    # ==================================================================
    # Person
    # ==================================================================

    async def resolve_person(self, query: str) -> PersonResult | None:
        """
        Search all providers for *query* in parallel, merge partial
        results into a single :class:`PersonResult`.
        """
        res, _ = await self._resolve_person_checked(query)
        return res

    async def _resolve_person_checked(self, query: str) -> tuple[PersonResult | None, bool]:
        """Resolve person and report whether the outcome is authoritative (no transient errors)."""
        errors: list[str] = []

        async def _call(p: "BaseProvider") -> Any:
            try:
                return await p.search_person(query)
            except Exception as exc:
                errors.append(p.name)
                logger.warning("Provider '%s' failed for query '%s': %s", p.name, query, exc)
                return None

        raw_results = await asyncio.gather(*[_call(p) for p in self.providers])

        def _norm_name(text: str | None) -> str:
            return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", (text or "").lower())).strip()

        q_norm = _norm_name(query)

        _verified_production_roles = {
            "actor", "voice actor", "director", "writer",
            "producer", "executive producer", "co-producer", "associate producer",
            "composer", "cinematographer", "editor",
        }
        _production_contributor_roles = {
            "director", "writer", "producer", "executive producer",
            "co-producer", "associate producer", "composer", "cinematographer", "editor",
        }
        _core_craft_roles = {
            "actor", "voice actor", "director", "writer",
            "composer", "cinematographer", "editor",
        }

        def _work_roles(w: WorkCredit) -> set[str]:
            return {
                part.strip().lower()
                for part in (w.role or "").split("/")
                if part.strip()
            }

        def _has_primary_screen_credits(r: PersonResult) -> bool:
            has_doc_subject = any(
                "documentary subject" in _work_roles(w) for w in r.works
            )
            for w in r.works:
                if getattr(w, "_is_questionable", False):
                    continue
                if not (_work_roles(w) & _verified_production_roles):
                    continue
                if r._is_screen_professional is False and has_doc_subject and not (w.id or w.year):
                    continue
                return True
            return False

        def _is_screen_professional_candidate(r: PersonResult) -> bool:
            if r._is_screen_professional is True:
                return True
            if r._is_screen_professional is False:
                return False
            return any(
                bool(_work_roles(w) & _core_craft_roles)
                for w in r.works
            )

        def _classify_name_match(q_str: str, cand_name: str | None) -> tuple[str, float]:
            qn = _norm_name(q_str)
            cn = _norm_name(cand_name)
            if not qn or not cn:
                return ("fuzzy", 0.0)
            if qn == cn:
                return ("exact", 1.0)
            if qn.replace(" ", "") == cn.replace(" ", ""):
                return ("alias", 0.99)
            return ("fuzzy", difflib.SequenceMatcher(None, qn, cn).ratio())

        def _is_name_match_acceptable(q_str: str, cand_name: str | None) -> bool:
            match_kind, score = _classify_name_match(q_str, cand_name)
            if match_kind in ("exact", "alias"):
                return True
            q_tokens = _norm_name(q_str).split()
            c_tokens = _norm_name(cand_name).split()
            # Reject silent substitution when a middle name/initial distinguishes two identities
            if (
                len(q_tokens) >= 2
                and len(c_tokens) >= 2
                and len(q_tokens) != len(c_tokens)
                and q_tokens[0] == c_tokens[0]
                and q_tokens[-1] == c_tokens[-1]
            ):
                return False
            if len(_norm_name(q_str)) <= 3 and len(q_tokens) <= 1:
                return False
            return score >= 0.88

        def _is_credible(r: PersonResult) -> bool:
            has_verified_credits = _has_primary_screen_credits(r)
            has_verified_occ = r._is_screen_professional is True
            if not (has_verified_credits or has_verified_occ):
                return False
            return _is_name_match_acceptable(query, r.name)

        # Primary candidates must pass domain credibility + name match rules;
        # other results can only enrich a matching identity.
        all_results: list[PersonResult] = [
            r for r in raw_results if isinstance(r, PersonResult)
        ]
        credible: list[PersonResult] = [r for r in all_results if _is_credible(r)]
        if not credible:
            any_degraded = any(getattr(r, "_is_degraded", False) for r in all_results)
            return None, (not errors and not any_degraded)

        def _sort_key(r: PersonResult) -> tuple[int, int, int, int, int]:
            match_kind, _ = _classify_name_match(query, r.name)
            prof_rank = 0 if _is_screen_professional_candidate(r) else 1
            credits_rank = 0 if _has_primary_screen_credits(r) else 1
            id_rank = 0 if (r.imdb_id or r.tmdb_id) else 1
            match_rank = 0 if match_kind == "exact" else (1 if match_kind == "alias" else 2)
            src_rank = min((_SOURCE_PRIORITY.get(s.value, 99) for s in r.sources), default=99)
            return (prof_rank, match_rank, credits_rank, id_rank, src_rank)

        credible.sort(key=_sort_key)
        all_results.sort(key=_sort_key)

        # Merge conservatively: never merge conflicting identities
        merged = credible[0]
        healthy_authoritative = (
            any(s.value in ("tmdb", "imdb") for s in merged.sources)
            and not getattr(merged, "_is_degraded", False)
        )
        for other in all_results:
            if other is merged:
                continue
            if self._is_same_person(merged, other):
                other_degraded = getattr(other, "_is_degraded", False)
                other_healthy_auth = (
                    any(s.value in ("tmdb", "imdb") for s in other.sources)
                    and not other_degraded
                )
                merged.merge(other)
                if other_healthy_auth:
                    healthy_authoritative = True
                if merged._is_screen_professional is None and other._is_screen_professional is not None:
                    merged._is_screen_professional = other._is_screen_professional
                if other_degraded and not healthy_authoritative:
                    merged._is_degraded = True
            else:
                logger.info(
                    "Skipping conflicting person merge: '%s' vs '%s'",
                    merged.name,
                    other.name,
                )

        if errors and not healthy_authoritative:
            merged._is_degraded = True

        # Re-evaluate primary screen credits after merging occupation metadata from all providers
        if merged._is_screen_professional is False and not _has_primary_screen_credits(merged):
            return None, (not errors and not merged._is_degraded)

        # Distinguish a one-off guest voice cameo or primary documentary subject on a
        # non-entertainment figure from genuine actors, production contributors, or career voice actors.
        if merged._is_screen_professional is False and merged.works:
            has_actor_or_prod = any(
                bool(_work_roles(w) & (_production_contributor_roles | {"actor"}))
                for w in merged.works
            )
            voice_credits = sum(
                1 for w in merged.works
                if bool(_work_roles(w) & {"voice actor"})
            )
            has_non_prof = any(
                not (_work_roles(w) & _verified_production_roles)
                for w in merged.works
            )
            if not has_actor_or_prod and voice_credits <= 1 and has_non_prof:
                return None, (not errors and not merged._is_degraded)

        is_authoritative = not merged._is_degraded and (healthy_authoritative or not errors)
        return merged, is_authoritative

    @staticmethod
    def _is_same_person(primary: PersonResult, candidate: PersonResult) -> bool:
        """
        Validate that two PersonResult objects refer to the same person
        before merging, rejecting conflicting IDs, birthdays, or distinct
        name tokens (e.g. 'Michael Jordan' vs 'Michael B. Jordan').
        """
        if primary.imdb_id and candidate.imdb_id and primary.imdb_id != candidate.imdb_id:
            return False
        if primary.tmdb_id and candidate.tmdb_id and primary.tmdb_id != candidate.tmdb_id:
            return False
        if primary.birthday and candidate.birthday and primary.birthday != candidate.birthday:
            return False

        # Strong identifier match overrides minor punctuation/spacing differences
        if (primary.imdb_id and primary.imdb_id == candidate.imdb_id) or (
            primary.tmdb_id and primary.tmdb_id == candidate.tmdb_id
        ) or (primary.birthday and primary.birthday == candidate.birthday):
            return True

        p_norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", (primary.name or "").lower())).strip()
        c_norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", (candidate.name or "").lower())).strip()
        if not p_norm or not c_norm:
            return True
        if p_norm.replace(" ", "") == c_norm.replace(" ", ""):
            return True
        return False

    # ==================================================================
    # Media
    # ==================================================================

    async def resolve_media(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        """
        Search all providers for *query* in parallel, merge partial
        results into a single :class:`MediaResult`.
        """
        res, _ = await self._resolve_media_checked(query, media_type)
        return res

    async def _resolve_media_checked(
        self, query: str, media_type: str = "movie"
    ) -> tuple[MediaResult | None, bool]:
        """Resolve media and report whether the outcome is authoritative (no transient errors)."""
        errors: list[str] = []

        async def _call(p: "BaseProvider") -> Any:
            try:
                return await p.search_media(query, media_type=media_type)
            except Exception as exc:
                errors.append(p.name)
                logger.warning("Provider '%s' failed for query '%s': %s", p.name, query, exc)
                return None

        raw_results = await asyncio.gather(*[_call(p) for p in self.providers])

        partial: list[MediaResult] = [
            r for r in raw_results if isinstance(r, MediaResult)
        ]
        if not partial:
            return None, (not errors)

        partial.sort(key=lambda r: min(
            (_SOURCE_PRIORITY.get(s.value, 99) for s in r.sources),
            default=99,
        ))

        merged = partial[0]
        for other in partial[1:]:
            merged.merge(other)
            if merged._is_degraded and not other._is_degraded and (merged.runtime or 0) > 0:
                merged._is_degraded = False

        return merged, (not errors and not merged._is_degraded)

    # ==================================================================
    # Universal
    # ==================================================================

    async def resolve_all(self, query: str) -> dict:
        """
        Run person + movie + TV searches concurrently and return all
        results in one dictionary.
        """
        person_task = self.resolve_person(query)
        movie_task = self.resolve_media(query, "movie")
        tv_task = self.resolve_media(query, "tv")

        person, movie, tv = await asyncio.gather(
            person_task, movie_task, tv_task
        )

        return {
            "person": person.to_dict() if person else None,
            "movie": movie.to_dict() if movie else None,
            "tv": tv.to_dict() if tv else None,
        }

    # ==================================================================
    # Movie Details & Person IMDb
    # ==================================================================

    async def resolve_movie_details(self, movie_id: int | str) -> dict:
        """Resolve movie details across providers in priority order."""
        sorted_providers = sorted(
            self.providers,
            key=lambda p: _SOURCE_PRIORITY.get(p.name, 99)
        )
        for p in sorted_providers:
            try:
                res = await p.get_movie_details(movie_id)
                if res and isinstance(res, dict) and (
                    res.get("director") != "N/A" or res.get("cast") or res.get("runtime", 0) > 0
                ):
                    return res
            except Exception as exc:
                logger.warning("Provider '%s' failed in get_movie_details: %s", p.name, exc)

        return {
            "runtime": 0,
            "director": "N/A",
            "writer": "N/A",
            "rating": 0,
            "production_countries": [],
            "production_companies": [],
            "cast": [],
        }

    async def resolve_person_imdb(self, person_id: int | str) -> dict | None:
        """Resolve person IMDb profile across providers in priority order."""
        sorted_providers = sorted(
            self.providers,
            key=lambda p: _SOURCE_PRIORITY.get(p.name, 99)
        )
        for p in sorted_providers:
            try:
                res = await p.get_person_imdb(person_id)
                if res:
                    return res
            except Exception as exc:
                logger.warning("Provider '%s' failed in get_person_imdb: %s", p.name, exc)
        return None

    # ==================================================================
    # TV Series & Seasons Hierarchy
    # ==================================================================

    async def resolve_tv_series(self, query_or_id: str) -> TVSeries | None:
        """
        Search all providers for *query_or_id* in parallel, merge partial
        results into a single :class:`TVSeries` hierarchy.
        """
        tasks = [
            self._safe_call(p.get_tv_series, query_or_id, p.name)
            for p in self.providers
        ]
        raw_results = await asyncio.gather(*tasks)

        partial: list[TVSeries] = [
            r for r in raw_results if isinstance(r, TVSeries)
        ]
        if not partial:
            return None

        partial.sort(key=lambda r: min(
            (_SOURCE_PRIORITY.get(s.value, 99) for s in r.sources),
            default=99,
        ))

        merged = partial[0]
        for other in partial[1:]:
            merged.merge(other)

        return merged

    async def resolve_season(self, series_id: str, season_number: int = 1) -> Season | None:
        """Resolve a specific season across providers in priority order."""
        sorted_providers = sorted(
            self.providers,
            key=lambda p: _SOURCE_PRIORITY.get(p.name, 99)
        )
        for p in sorted_providers:
            try:
                res = await p.get_season_details(series_id, season_number=season_number)
                if res and isinstance(res, Season):
                    return res
            except Exception as exc:
                logger.warning("Provider '%s' failed in get_season_details: %s", p.name, exc)

        # Fallback to resolve_tv_series
        series = await self.resolve_tv_series(series_id)
        if series:
            return series.get_season(season_number)
        return None

    async def resolve_seasons(self, series_id: str, season: int = 1) -> SeasonResult | None:
        """
        Fetch and merge TV season and episode data across providers in parallel.
        Merges media assets, credits, overviews, ratings, and standardized air dates.
        """
        tasks = [
            self._safe_call(p.get_seasons, series_id, p.name, season=season)
            for p in self.providers
        ]
        raw_results = await asyncio.gather(*tasks)

        # Normalize any dict results to SeasonResult if returned by legacy scrapers
        partial: list[SeasonResult] = []
        for r in raw_results:
            if isinstance(r, SeasonResult):
                partial.append(r)
            elif isinstance(r, dict) and r.get("episodes"):
                ep_objs = []
                for ep_raw in r.get("episodes", []):
                    if isinstance(ep_raw, EpisodeResult):
                        ep_objs.append(ep_raw)
                    elif isinstance(ep_raw, dict):
                        ep_objs.append(
                            EpisodeResult(
                                episode_number=ep_raw.get("episode_number", 1),
                                season_number=season,
                                overall_index=ep_raw.get("overall_index"),
                                title=ep_raw.get("title") or f"Episode {ep_raw.get('episode_number', 1)}",
                                overview=ep_raw.get("overview"),
                                thumbnail_url=ep_raw.get("thumbnail_url") or ep_raw.get("image") or ep_raw.get("thumbnail"),
                                air_date=ep_raw.get("air_date"),
                                runtime=ep_raw.get("runtime"),
                                rating=ep_raw.get("rating"),
                                vote_count=ep_raw.get("vote_count"),
                                director=ep_raw.get("director") if ep_raw.get("director") != "N/A" else None,
                                writer=ep_raw.get("writer") if ep_raw.get("writer") != "N/A" else None,
                            )
                        )
                partial.append(
                    SeasonResult(
                        series_id=r.get("series_id", series_id),
                        season_number=r.get("season", season),
                        total_seasons=r.get("total_seasons"),
                        title=r.get("title"),
                        overview=r.get("overview"),
                        air_date=r.get("air_date"),
                        episodes=ep_objs,
                    )
                )

        if not partial:
            # Fallback to resolve_season
            season_obj = await self.resolve_season(series_id, season_number=season)
            if season_obj and season_obj.episodes:
                ep_objs = [
                    EpisodeResult(
                        episode_number=ep.episode_number or idx,
                        season_number=season,
                        title=ep.title or f"Episode {ep.episode_number or idx}",
                        overview=ep.overview,
                        thumbnail_url=ep.image_url,
                        air_date=ep.air_date,
                        rating=ep.rating,
                    )
                    for idx, ep in enumerate(season_obj.episodes, start=1)
                ]
                return SeasonResult(
                    series_id=series_id,
                    season_number=season,
                    title=season_obj.title,
                    air_date=season_obj.air_date,
                    overview=season_obj.overview,
                    episodes=ep_objs,
                )
            return None

        # Sort partial by provider priority
        partial.sort(key=lambda r: min(
            (_SOURCE_PRIORITY.get(s.value, 99) for s in r.sources),
            default=99,
        ))

        # Merge in priority order
        merged = partial[0]
        for other in partial[1:]:
            merged.merge(other)

        merged.sort_episodes()
        return merged

    async def resolve_seasons_batch(
        self, series_id: str, seasons: list[int]
    ) -> list[SeasonResult]:
        """
        Asynchronously batch fetch and merge multiple seasons concurrently
        without blocking the main event loop.
        """
        tasks = [self.resolve_seasons(series_id, season=s) for s in seasons]
        results = await asyncio.gather(*tasks)
        return [r for r in results if r is not None]

    async def resolve_media_stills(self, title_id: str) -> dict | None:
        """Resolve media stills and photo gallery across providers."""
        for p in self.providers:
            try:
                res = await p.get_media_stills(title_id)
                if res and isinstance(res, dict) and res.get("images"):
                    return res
            except Exception as exc:
                logger.warning("Provider '%s' failed in get_media_stills: %s", p.name, exc)
        return None

    # ==================================================================
    # Internal
    # ==================================================================

    @staticmethod
    async def _safe_call(coro_func, query: str, provider_name: str, **kwargs):
        """
        Call a provider coroutine and catch any exception so one
        broken provider cannot take down the entire resolve pipeline.
        """
        try:
            return await coro_func(query, **kwargs)
        except Exception as exc:
            logger.warning(
                "Provider '%s' failed for query '%s': %s",
                provider_name, query, exc,
            )
            return None
