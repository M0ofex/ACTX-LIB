"""
ACTX — Person / Actor data models.

Defines the unified schema for person search results regardless of whether
the data was scraped from IMDb, fetched from Wikipedia, or pulled from TMDB.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .base import BaseResult, DataSource


@dataclass
class WorkCredit:
    """A single film / TV credit for an actor or crew member."""
    id: int | str | None = None          # TMDB or IMDb ID
    title: str | None = None
    role: str | None = None              # Character name or crew job
    year: str | None = None              # Release year (e.g. "2020")
    poster_url: str | None = None
    media_type: str | None = None        # "movie" | "tv"
    rating: float | None = None
    popularity: float | None = None

    def to_dict(self) -> dict[str, Any]:
        from dataclasses import asdict
        d = asdict(self)
        d["character"] = self.role or "Unverified"
        d["release"] = self.year or "N/A"
        d["poster"] = self.poster_url
        return d


@dataclass
class PersonResult(BaseResult):
    """
    Unified schema for an actor / person lookup.

    Fields are populated from one or more providers and merged by the
    :class:`~actx.resolver.DataResolver`.
    """
    name: str | None = None
    imdb_id: str | None = None            # e.g. "nm0000158"
    tmdb_id: int | None = None
    biography: str | None = None          # From Wikipedia or TMDB
    birthday: str | None = None           # "YYYY-MM-DD"
    deathday: str | None = None
    birthplace: str | None = None
    image_url: str | None = None
    imdb_url: str | None = None
    works: list[WorkCredit] = field(default_factory=list)
    _is_screen_professional: bool | None = field(default=None, init=False, repr=False)

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d.pop("_is_screen_professional", None)
        d["works"] = [w.to_dict() for w in self.works]
        d["image"] = self.image_url
        d["place"] = self.birthplace or "N/A"
        d["birthday"] = self.birthday or "N/A"
        if not d.get("imdb_url") and self.imdb_id:
            d["imdb_url"] = f"https://www.imdb.com/name/{self.imdb_id}/"
        return d

    # ------------------------------------------------------------------
    # Merge
    # ------------------------------------------------------------------

    def merge(self, other: "PersonResult") -> "PersonResult":
        """
        Merge *other* into this result.  Empty / missing fields in *self*
        are filled from *other*.  Works lists are combined (de-duplicated
        by title).
        """
        simple_fields = [
            "name", "imdb_id", "tmdb_id", "biography", "birthday",
            "deathday", "birthplace", "image_url", "imdb_url",
        ]
        for f in simple_fields:
            self._merge_field(f, other)

        # Merge works: keep existing, add new ones by title
        existing_titles = {w.title for w in self.works if w.title}
        for w in other.works:
            if w.title and w.title not in existing_titles:
                self.works.append(w)
                existing_titles.add(w.title)

        # Track all contributing sources
        for src in other.sources:
            if src not in self.sources:
                self.sources.append(src)

        return self
