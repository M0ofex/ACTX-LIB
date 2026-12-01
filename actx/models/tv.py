"""
ACTX — TV Series, Season, and Episode data models.

Defines the hierarchical schema for deep TV series data representation
under pure zero-key architecture.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from .base import BaseResult, DataSource
from .media import CastMember


@dataclass
class Episode:
    """A single episode in a TV series season."""
    episode_number: int | None = None
    title: str | None = None
    air_date: str | None = None
    overview: str | None = None
    rating: float | None = None
    image_url: str | None = None
    imdb_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this episode to a plain dictionary."""
        d = asdict(self)
        d["image"] = self.image_url
        return d


@dataclass
class Season:
    """
    A single season or story arc in a TV series.

    Captures season numbers, custom arc names, air dates, overviews,
    posters, episode counts, and flags for specials.
    """
    season_number: int = 1
    title: str | None = None              # Handles named story arcs or "Season N"
    air_date: str | None = None           # Handles ISO dates, TBA, or None
    overview: str | None = None           # Defaults to None if unavailable
    poster_url: str | None = None
    episode_count: int = 0
    is_special: bool = False              # True for Season 0, specials, or minisodes
    episodes: list[Episode] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this season and all nested episodes to a dictionary."""
        d = asdict(self)
        d["name"] = self.title or f"Season {self.season_number}"
        d["title"] = self.title or f"Season {self.season_number}"
        d["episode_count"] = self.episode_count or len(self.episodes)
        d["poster"] = self.poster_url
        d["episodes"] = [ep.to_dict() for ep in self.episodes]
        return d


@dataclass
class TVSeries(BaseResult):
    """
    Unified deep hierarchical model for a TV series.

    Includes series-level metadata (total seasons/episodes, status,
    network, genres, cast) and season-level structures.
    """
    title: str | None = None
    imdb_id: str | None = None
    tmdb_id: int | None = None
    total_seasons: int = 0
    total_episodes: int = 0
    status: str | None = None             # "Ongoing" | "Ended"
    genres: list[str] = field(default_factory=list)
    network: str | None = None            # Original network/platform (e.g. AMC, HBO, Netflix)
    overview: str | None = None
    poster_url: str | None = None
    rating: float | None = None
    release_date: str | None = None
    creator: str | None = None
    cast: list[CastMember] = field(default_factory=list)
    seasons: list[Season] = field(default_factory=list)
    imdb_url: str | None = None

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Serialize this TV series and all nested seasons to a dictionary."""
        d = super().to_dict()
        d["id"] = self.tmdb_id if self.tmdb_id is not None else self.imdb_id
        d["type"] = "tv"
        d["poster"] = self.poster_url
        d["rating"] = self.rating
        d["status"] = self.status
        d["creator"] = self.creator or "N/A"
        d["network"] = self.network or "N/A"
        d["total_seasons"] = self.total_seasons or len([s for s in self.seasons if not s.is_special])
        d["total_episodes"] = self.total_episodes or sum(s.episode_count for s in self.seasons)
        d["cast"] = [c.to_dict() for c in self.cast]
        d["seasons"] = [s.to_dict() for s in self.seasons]
        if not d.get("imdb_url") and self.imdb_id:
            d["imdb_url"] = f"https://www.imdb.com/title/{self.imdb_id}/"
        return d

    # ------------------------------------------------------------------
    # Season Access Helper
    # ------------------------------------------------------------------

    def get_season(self, season_number: int) -> Season | None:
        """Find a season by its season number."""
        for s in self.seasons:
            if s.season_number == season_number:
                return s
        return None

    # ------------------------------------------------------------------
    # Merge
    # ------------------------------------------------------------------

    def merge(self, other: "TVSeries") -> "TVSeries":
        """
        Merge *other* into this TV series result.
        Empty or missing fields in *self* are filled from *other*.
        """
        simple_fields = [
            "title", "imdb_id", "tmdb_id", "status", "network",
            "overview", "poster_url", "rating", "release_date",
            "creator", "imdb_url",
        ]
        for f in simple_fields:
            self._merge_field(f, other)

        if not self.total_seasons and other.total_seasons:
            self.total_seasons = other.total_seasons
            if other.sources:
                self._field_sources["total_seasons"] = other.sources[0].value
        if not self.total_episodes and other.total_episodes:
            self.total_episodes = other.total_episodes
            if other.sources:
                self._field_sources["total_episodes"] = other.sources[0].value

        # Merge genres
        if other.genres:
            had_genres = bool(self.genres)
            existing_genres = set(self.genres)
            added_genres = [g for g in other.genres if g and g not in existing_genres]
            if added_genres:
                self.genres.extend(added_genres)
                if not had_genres and other.sources:
                    self._field_sources["genres"] = other.sources[0].value
                elif "genres" not in self._field_sources and self.sources:
                    self._field_sources["genres"] = self.sources[0].value

        # Merge cast
        existing_names = {c.name for c in self.cast if c.name}
        added_cast = [c for c in other.cast if c.name and c.name not in existing_names]
        if added_cast:
            had_cast = bool(self.cast)
            self.cast.extend(added_cast)
            if not had_cast and other.sources:
                self._field_sources["cast"] = other.sources[0].value
            elif "cast" not in self._field_sources and self.sources:
                self._field_sources["cast"] = self.sources[0].value

        # Merge seasons
        had_seasons = bool(self.seasons)
        existing_seasons = {s.season_number: s for s in self.seasons}
        for other_season in other.seasons:
            if other_season.season_number not in existing_seasons:
                self.seasons.append(other_season)
                existing_seasons[other_season.season_number] = other_season
                if not had_seasons and other.sources:
                    self._field_sources["seasons"] = other.sources[0].value
                elif "seasons" not in self._field_sources and self.sources:
                    self._field_sources["seasons"] = self.sources[0].value
            else:
                target = existing_seasons[other_season.season_number]
                # Merge season fields if target has gaps
                if not target.title and other_season.title:
                    target.title = other_season.title
                elif target.title == f"Season {target.season_number}" and other_season.title and other_season.title != target.title:
                    target.title = other_season.title  # Upgrade generic title to custom arc title
                if not target.air_date and other_season.air_date:
                    target.air_date = other_season.air_date
                if not target.overview and other_season.overview:
                    target.overview = other_season.overview
                if not target.poster_url and other_season.poster_url:
                    target.poster_url = other_season.poster_url
                if not target.episode_count and other_season.episode_count:
                    target.episode_count = other_season.episode_count
                if not target.episodes and other_season.episodes:
                    target.episodes = list(other_season.episodes)
                elif other_season.episodes:
                    existing_ep_nums = {ep.episode_number for ep in target.episodes if ep.episode_number is not None}
                    for ep in other_season.episodes:
                        if ep.episode_number not in existing_ep_nums:
                            target.episodes.append(ep)

        # Sort seasons by season_number
        self.seasons.sort(key=lambda s: s.season_number)

        # Track sources
        for src in other.sources:
            if src not in self.sources:
                self.sources.append(src)

        return self
