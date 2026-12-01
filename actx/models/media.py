"""
ACTX — Media (Movie / TV) data models.

Defines the unified schema for media search results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .base import BaseResult, DataSource


@dataclass
class CastMember:
    """A single cast member in a movie or TV show."""
    id: int | str | None = None
    name: str | None = None
    role: str | None = None            # Character name
    image_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        from dataclasses import asdict
        d = asdict(self)
        d["image"] = self.image_url
        return d


@dataclass
class MediaResult(BaseResult):
    """
    Unified schema for a movie or TV show lookup.

    Fields are populated from one or more providers and merged by the
    :class:`~actx.resolver.DataResolver`.
    """
    title: str | None = None
    media_type: str | None = None         # "movie" | "tv"
    imdb_id: str | None = None
    tmdb_id: int | None = None
    overview: str | None = None
    poster_url: str | None = None
    release_date: str | None = None
    rating: float | None = None
    genres: list[str] = field(default_factory=list)
    runtime: int | None = None
    status: str | None = None
    director: str | None = None
    writer: str | None = None
    cast: list[CastMember] = field(default_factory=list)
    budget: int | None = None              # Movies only
    production_countries: list[str] = field(default_factory=list)
    production_companies: list[str] = field(default_factory=list)
    seasons_count: int | None = None       # TV only
    episodes_count: int | None = None      # TV only
    creator: str | None = None             # TV only
    network: str | None = None             # TV only
    seasons: list[Any] = field(default_factory=list)  # TV only
    imdb_url: str | None = None

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["id"] = self.tmdb_id if self.tmdb_id is not None else self.imdb_id
        d["type"] = self.media_type
        d["poster"] = self.poster_url
        d["rating"] = self.rating
        d["status"] = self.status
        d["runtime"] = self.runtime or 0
        d["budget"] = self.budget or 0
        d["director"] = self.director or "N/A"
        d["writer"] = self.writer or "N/A"
        d["creator"] = self.creator or "N/A"
        d["network"] = self.network or "N/A"
        d["seasons_count"] = self.seasons_count or 0
        d["episodes_count"] = self.episodes_count or 0
        d["seasons"] = [s.to_dict() if hasattr(s, "to_dict") else s for s in self.seasons]
        d["crew"] = []
        if self.director and self.director != "N/A":
            d["crew"].append({"name": self.director, "role": "Director", "job": "Director"})
        if self.writer and self.writer != "N/A":
            d["crew"].append({"name": self.writer, "role": "Writer", "job": "Writer"})
        d["cast"] = [c.to_dict() for c in self.cast]
        if not d.get("imdb_url") and self.imdb_id:
            d["imdb_url"] = f"https://www.imdb.com/title/{self.imdb_id}/"
        return d

    def to_tv_series(self) -> Any:
        """Convert this MediaResult to a TVSeries hierarchical instance."""
        from .tv import TVSeries, Season
        return TVSeries(
            title=self.title,
            imdb_id=self.imdb_id,
            tmdb_id=self.tmdb_id,
            total_seasons=self.seasons_count or len(self.seasons),
            total_episodes=self.episodes_count or sum(getattr(s, "episode_count", 0) for s in self.seasons),
            status=self.status,
            genres=list(self.genres),
            network=self.network,
            overview=self.overview,
            poster_url=self.poster_url,
            rating=self.rating,
            release_date=self.release_date,
            creator=self.creator,
            cast=list(self.cast),
            seasons=[s if isinstance(s, Season) else Season(**s) for s in self.seasons],
            imdb_url=self.imdb_url,
            sources=list(self.sources),
        )

    # ------------------------------------------------------------------
    # Merge
    # ------------------------------------------------------------------

    def merge(self, other: "MediaResult") -> "MediaResult":
        """
        Merge *other* into this result.  Empty / missing fields in *self*
        are filled from *other*.
        """
        simple_fields = [
            "title", "media_type", "imdb_id", "tmdb_id", "overview",
            "poster_url", "release_date", "rating", "runtime", "status",
            "director", "writer", "budget", "seasons_count",
            "episodes_count", "creator", "network", "imdb_url",
        ]
        for f in simple_fields:
            self._merge_field(f, other)

        # Upgrade zeroed numeric fields when incoming has a positive value
        for nf in ("runtime", "budget", "seasons_count", "episodes_count"):
            cur_val = getattr(self, nf, None)
            inc_val = getattr(other, nf, None)
            if (cur_val is None or cur_val == 0) and inc_val:
                setattr(self, nf, inc_val)
                if other.sources:
                    self._field_sources[nf] = other.sources[0].value

        # Upgrade year-only release_date (e.g. "2010") with a full date ("2010-07-16")
        if (
            isinstance(self.release_date, str)
            and len(self.release_date) == 4
            and self.release_date.isdigit()
            and isinstance(other.release_date, str)
            and len(other.release_date) > 4
            and other.release_date.startswith(self.release_date)
        ):
            self.release_date = other.release_date
            if other.sources:
                self._field_sources["release_date"] = other.sources[0].value

        # Merge seasons if available
        if not self.seasons and other.seasons:
            self.seasons = list(other.seasons)
            if other.sources:
                self._field_sources["seasons"] = other.sources[0].value

        # Merge lists (genres, countries, companies) — deduplicated union
        for list_field in ("genres", "production_countries", "production_companies"):
            current: list = getattr(self, list_field)
            incoming: list = getattr(other, list_field)
            if incoming:
                seen = set(current)
                added = [item for item in incoming if item and item not in seen]
                if added:
                    had_current = bool(current)
                    current.extend(added)
                    if not had_current and other.sources:
                        self._field_sources[list_field] = other.sources[0].value
                    elif list_field not in self._field_sources and self.sources:
                        self._field_sources[list_field] = self.sources[0].value

        # Merge cast: keep existing, add new by name
        existing_names = {c.name for c in self.cast if c.name}
        added_cast = [c for c in other.cast if c.name and c.name not in existing_names]
        if added_cast:
            had_cast = bool(self.cast)
            self.cast.extend(added_cast)
            if not had_cast and other.sources:
                self._field_sources["cast"] = other.sources[0].value
            elif "cast" not in self._field_sources and self.sources:
                self._field_sources["cast"] = self.sources[0].value

        # Track sources
        for src in other.sources:
            if src not in self.sources:
                self.sources.append(src)

        return self
