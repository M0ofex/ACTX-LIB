"""
ACTX — Episode and Season data models.

Defines the unified schema for TV season episodes, media assets,
chronological ordering, and multi-provider merging.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from actx.models.base import BaseResult, DataSource
from actx.models.media import CastMember
from actx.utils import (
    normalize_air_date,
    clean_overview,
    format_episode_thumbnail,
    parse_runtime_minutes,
)


@dataclass
class EpisodeResult(BaseResult):
    """
    Unified schema for a single TV episode.

    Fields are populated from one or more providers (TVMaze, Wikipedia, IMDb, TMDB)
    and merged by the :class:`~actx.resolver.DataResolver`.
    """
    episode_number: int = 1
    season_number: int = 1
    overall_index: int | None = None       # Absolute/overall index across entire series
    title: str = "Episode 1"
    overview: str | None = None            # Full synopsis/overview
    thumbnail_url: str | None = None       # High-resolution episode still
    air_date: str | None = None            # Standardized 'YYYY-MM-DD'
    runtime: int | None = None             # Runtime in minutes
    rating: float | None = None            # User rating (e.g. 8.5)
    vote_count: int | None = None          # Rating vote count
    director: str | None = None            # Director credit
    writer: str | None = None              # Writer credit
    guest_stars: list[CastMember] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Defensive fallback for episode title
        if not self.title or not str(self.title).strip():
            self.title = f"Episode {self.episode_number}"
        else:
            self.title = str(self.title).strip()

        # Normalize air date defensively
        if self.air_date:
            self.air_date = normalize_air_date(self.air_date)

        # Clean overview text
        if self.overview:
            self.overview = clean_overview(self.overview)

        # Defensive runtime parsing
        if self.runtime is not None:
            self.runtime = parse_runtime_minutes(self.runtime)

        # Defensive rating parsing
        if self.rating is not None:
            try:
                self.rating = round(float(self.rating), 1)
            except (ValueError, TypeError):
                self.rating = None

        # Defensive vote count parsing
        if self.vote_count is not None:
            try:
                self.vote_count = int(self.vote_count)
            except (ValueError, TypeError):
                self.vote_count = None

    def get_thumbnail(self, fallback: bool = True) -> str | None:
        """Return the episode thumbnail, optionally falling back to a placeholder."""
        return format_episode_thumbnail(
            self.thumbnail_url,
            season=self.season_number,
            episode=self.episode_number,
            fallback=fallback,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this episode to a JSON-safe dictionary with fallback thumbnail."""
        thumb = self.get_thumbnail(fallback=True)
        return {
            "episode_number": self.episode_number,
            "season_number": self.season_number,
            "overall_index": self.overall_index,
            "absolute_number": self.overall_index,
            "title": self.title or f"Episode {self.episode_number}",
            "overview": self.overview,
            "thumbnail_url": thumb,
            "thumbnail": thumb,
            "image": thumb,
            "air_date": self.air_date,
            "runtime": self.runtime,
            "rating": self.rating,
            "vote_count": self.vote_count,
            "director": self.director or "N/A",
            "writer": self.writer or "N/A",
            "guest_stars": [g.to_dict() for g in self.guest_stars],
            "sources": [s.value for s in self.sources],
        }

    def __getitem__(self, key: str) -> Any:
        d = self.to_dict()
        if key in d:
            return d[key]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)

    def __contains__(self, key: str) -> bool:
        return key in self.to_dict()

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def merge(self, other: "EpisodeResult") -> "EpisodeResult":
        """Merge another episode result into self."""
        simple_fields = [
            "overall_index", "overview", "thumbnail_url",
            "air_date", "runtime", "rating", "vote_count",
            "director", "writer",
        ]
        for f in simple_fields:
            self._merge_field(f, other)

        # Title: replace generic fallback with real title if available
        generic_default = f"Episode {self.episode_number}"
        if self.title == generic_default and other.title and other.title != generic_default:
            self.title = other.title

        # Guest stars union
        existing_names = {g.name for g in self.guest_stars if g.name}
        for g in other.guest_stars:
            if g.name and g.name not in existing_names:
                self.guest_stars.append(g)
                existing_names.add(g.name)

        # Track sources
        for src in other.sources:
            if src not in self.sources:
                self.sources.append(src)

        return self


@dataclass
class SeasonResult(BaseResult):
    """
    Unified schema for a TV season containing an ordered array of episodes.
    """
    series_id: str = ""
    season_number: int = 1
    total_seasons: int | None = None
    title: str | None = None
    overview: str | None = None
    air_date: str | None = None
    episodes: list[EpisodeResult] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.air_date:
            self.air_date = normalize_air_date(self.air_date)
        if self.overview:
            self.overview = clean_overview(self.overview)
        # Guarantee chronological ordering
        self.sort_episodes()

    def sort_episodes(self) -> None:
        """Sort episodes in ascending chronological order by episode number."""
        self.episodes.sort(key=lambda ep: (ep.season_number, ep.episode_number))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this season and its episodes to a JSON-safe dictionary."""
        self.sort_episodes()
        return {
            "series_id": self.series_id,
            "season_number": self.season_number,
            "season": self.season_number,
            "total_seasons": self.total_seasons,
            "title": self.title or f"Season {self.season_number}",
            "name": self.title or f"Season {self.season_number}",
            "overview": self.overview,
            "air_date": self.air_date,
            "episodes_count": len(self.episodes),
            "episodes": [ep.to_dict() for ep in self.episodes],
            "sources": [s.value for s in self.sources],
        }

    def __getitem__(self, key: str) -> Any:
        d = self.to_dict()
        if key in d:
            return d[key]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)

    def __contains__(self, key: str) -> bool:
        return key in self.to_dict()

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def merge(self, other: "SeasonResult", add_missing_episodes: bool = True) -> "SeasonResult":
        """Merge another season result into self."""
        for f in ("total_seasons", "title", "overview", "air_date"):
            self._merge_field(f, other)

        # Merge matching episodes by episode_number
        ep_map = {ep.episode_number: ep for ep in self.episodes}
        for o_ep in other.episodes:
            if o_ep.episode_number in ep_map:
                ep_map[o_ep.episode_number].merge(o_ep)
            elif not self.episodes or add_missing_episodes:
                self.episodes.append(o_ep)
                ep_map[o_ep.episode_number] = o_ep

        self.sort_episodes()

        for src in other.sources:
            if src not in self.sources:
                self.sources.append(src)

        return self
